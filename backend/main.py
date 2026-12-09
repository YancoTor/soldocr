import os
import re
import uuid
import shutil
from fastapi import FastAPI, UploadFile, File, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
import requests
import json

from ocr_service import count_pdf_pages, iter_rendered_pages, run_inference, get_active_model_config, IMAGE_MODE_RESIZED, RAW_HQ_DEFAULT_DPI
from file_manager import create_zip_bundle, cleanup_old_files, cleanup_all_except
from database import init_db, get_db, SessionLocal
from queue_manager import join_queue, leave_queue, get_user_position, update_heartbeat, check_queue_state, set_status
import jobs
from jobs import processing_status, JobCancelled, check_cancel
from sqlalchemy.orm import Session
import asyncio

from contextlib import asynccontextmanager

# Directories
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
PROCESSED_DIR = os.path.join(BASE_DIR, "processed")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(PROCESSED_DIR, exist_ok=True)

# Start cleanup scheduler
# Start cleanup scheduler removed in favor of triggered cleanup
# start_cleanup_scheduler(PROCESSED_DIR)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Model is loaded in the external service
    print("Backend started. Connecting to Model Server...")
    init_db()

    # Tokens and jobs live in memory, so after a restart every queue row is an orphan (a stale
    # 'processing' row would block the queue forever): start with an empty queue.
    from database import QueueStatus
    db = SessionLocal()
    try:
        db.query(QueueStatus).delete()
        db.commit()
    finally:
        db.close()
    
    # Start background task for queue maintenance
    asyncio.create_task(queue_maintenance_loop())
    
    yield
    # Shutdown
    print("Shutting down...")
    # Clean up resources if needed

app = FastAPI(title="OCR Web App API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    #allow_origins=["*"],
    allow_origins=[
        "https://leptis.lllf.uam.es",
        "http://localhost",
        "http://localhost:5173", # Vite dev server
        "http://127.0.0.1:5173"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from typing import List


def safe_folder_name(filename: str, used: set) -> str:
    """
    Folder name for an uploaded PDF, derived from its file name: no directory parts, no path characters
    (a name like '../../x.pdf' must not write outside the session folder) and unique within the upload.
    """
    base = os.path.basename((filename or "").replace("\\", "/"))
    stem = os.path.splitext(base)[0]
    stem = re.sub(r"[^\w\-. ()\[\]]", "_", stem, flags=re.UNICODE).strip(" .")[:100] or "document"
    name, n = stem, 2
    while name.lower() in used:
        name = f"{stem}_{n}"
        n += 1
    used.add(name.lower())
    return name


class SecurityHeadersMiddleware:
    """Adds harmless hardening headers to every response (pure ASGI: does not interfere with background tasks)."""
    HEADERS = ((b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"strict-origin-when-cross-origin"))

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                headers += [(k, v) for k, v in self.HEADERS if k not in present]
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeadersMiddleware)

def _set_queue_status(user_id, new_status, only_from=("processing", "downloading", "active")):
    """Moves the user's queue entry to new_status (no-op if the user already left the queue)."""
    if user_id is None:
        return
    from database import QueueStatus
    db = SessionLocal()
    try:
        entry = db.query(QueueStatus).filter(QueueStatus.user_id == user_id).first()
        if entry and entry.status in only_from:
            set_status(db, user_id, new_status)
    except Exception as e:
        print(f"Error updating queue status in background: {e}")
    finally:
        db.close()

def process_files_background(session_id: str, file_data_list: list, user_id: int = None):
    """Background task to process files. Stops cleanly between pages if the user cancels."""
    status = processing_status[session_id]
    session_dir = os.path.join(PROCESSED_DIR, session_id)
    try:
        status["status"] = "processing"
        check_cancel(session_id)

        # Preprocessing depends on the model currently loaded (it cannot change while a job runs)
        model_cfg = get_active_model_config()
        image_mode = model_cfg.get("image_mode", IMAGE_MODE_RESIZED)
        image_dpi = model_cfg.get("image_dpi", RAW_HQ_DEFAULT_DPI)
        print(f"Session {session_id}: model={model_cfg.get('id')} image_mode={image_mode}")

        # 1. Process each file (render page -> OCR -> delete page image)
        for idx, file_data in enumerate(file_data_list):
            status["current_file"] = file_data["filename"]

            # The number of pages is known right away; pages are rendered one at a time, just before
            # their OCR, and the image is deleted afterwards (no need to keep hundreds of PNGs).
            total_pages = count_pdf_pages(file_data["pdf_path"])
            status["total_pages"] = total_pages
            status["current_page"] = 0

            for page_no, image_path in iter_rendered_pages(file_data["pdf_path"], file_data["file_subdir"], image_mode, image_dpi):
                check_cancel(session_id)
                status["current_page"] = page_no
                try:
                    run_inference(session_id, [image_path])
                finally:
                    try:
                        os.remove(image_path)
                    except OSError:
                        pass

            # Update progress (file level)
            status["processed_count"] = idx + 1

        check_cancel(session_id)

        # 3. Create Zip Bundle
        status["status"] = "zipping"
        zip_path = os.path.join(session_dir, "results.zip")
        create_zip_bundle(session_dir, zip_path)

        status["status"] = "complete"
        status["zip_path"] = zip_path

        # The user can now download: give them the download courtesy time (only if still in the queue)
        _set_queue_status(user_id, "downloading", only_from=("processing",))

    except JobCancelled:
        print(f"Session {session_id} cancelled by the user.")
        status["status"] = "cancelled"
        shutil.rmtree(session_dir, ignore_errors=True)
        jobs.release_job(user_id, session_id)
        _set_queue_status(user_id, "active", only_from=("processing",))

    except Exception as e:
        print(f"Error in background task: {e}")
        status["status"] = "error"
        status["error"] = str(e)
        # Give the turn back to the user (otherwise the 'processing' state never expires)
        _set_queue_status(user_id, "active", only_from=("processing",))

from fastapi import FastAPI, UploadFile, File, BackgroundTasks, HTTPException, Header, Depends
from pydantic import BaseModel
from auth import verify_user, create_token, verify_token, cleanup_tokens

async def queue_maintenance_loop():
    loop = asyncio.get_event_loop()
    while True:
        try:
            # Run synchronous DB check in a threadpool to avoid blocking event loop
            await loop.run_in_executor(None, run_check_queue_state)
        except Exception as e:
            print(f"Queue maintenance error: {e}")
        await asyncio.sleep(5) # Check every 5 seconds

def run_check_queue_state():
    db = SessionLocal()
    try:
        check_queue_state(db)
    finally:
        db.close()

# ... (imports)

class LoginRequest(BaseModel):
    username: str
    password: str

@app.post("/login")
def login(request: LoginRequest, db: Session = Depends(get_db)):
    user = verify_user(db, request.username, request.password)
    if user:
        token = create_token(user.id)
        cleanup_tokens() # Opportunistic cleanup
        
        # Auto-join queue on login
        join_queue(db, user.id)
        
        return {"token": token}
    raise HTTPException(status_code=401, detail="Invalid credentials")

@app.get("/queue/status")
def get_queue_status_endpoint(x_token: str = Header(None), db: Session = Depends(get_db)):
    user_id = verify_token(x_token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    result = get_user_position(db, user_id)
    # The job this user left running (or finished) in the background, so the web can pick it up again
    # after a reload / new login
    result["job"] = jobs.job_info(user_id)
    return result

@app.post("/queue/heartbeat")
def heartbeat_endpoint(x_token: str = Header(None), db: Session = Depends(get_db)):
    user_id = verify_token(x_token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    update_heartbeat(db, user_id)
    return {"status": "ok"}

@app.post("/queue/continue")
def continue_session_endpoint(x_token: str = Header(None), db: Session = Depends(get_db)):
    user_id = verify_token(x_token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    if jobs.is_running(user_id):
        raise HTTPException(status_code=409, detail="Hay un procesamiento en curso.")
    # The user is done with the previous job (downloaded it, or acknowledged the error)
    jobs.release_job(user_id)
    # Reset status to active (from downloading or other)
    set_status(db, user_id, "active")
    return {"status": "ok"}

@app.post("/queue/leave")
def leave_queue_endpoint(x_token: str = Header(None), db: Session = Depends(get_db)):
    user_id = verify_token(x_token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    
    # Leaving cancels a running job; a finished one is just forgotten (files purged after 24 h)
    jobs.drop_job(user_id, delete_files=False)
    leave_queue(db, user_id)
    return {"status": "ok"}

@app.post("/cancel")
def cancel_job_endpoint(x_token: str = Header(None)):
    user_id = verify_token(x_token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    if not jobs.request_cancel(user_id):
        raise HTTPException(status_code=404, detail="No hay ningún procesamiento en curso.")
    # The worker stops after the page it is working on and cleans up
    return {"status": "cancelling"}

@app.post("/upload")
def upload_pdf(
    background_tasks: BackgroundTasks, 
    files: List[UploadFile] = File(...),
    x_token: str = Header(None),
    db: Session = Depends(get_db)
):
    user_id = verify_token(x_token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    # Check Queue Status
    q_status = get_user_position(db, user_id)
    if q_status["status"] not in ["active", "downloading"]: # downloading users can re-upload? Maybe yes if they are fast.
        # Actually, if they are downloading, they have the lock. They can start over.
        # But if they are 'waiting', they cannot.
        if q_status["position"] != 0:
             raise HTTPException(status_code=403, detail="No es tu turno. Por favor espera en la cola.")

    # One job per user at a time
    if jobs.is_running(user_id):
        raise HTTPException(status_code=409, detail="Ya tienes un procesamiento en curso.")
    jobs.release_job(user_id)  # forget a previous finished job

    # Update status to processing
    set_status(db, user_id, "processing")

    print(f"Received upload request with {len(files)} files.")
    
    # Create a unique session ID for this upload batch
    session_id = str(uuid.uuid4())
    session_dir = os.path.join(PROCESSED_DIR, session_id)
    os.makedirs(session_dir, exist_ok=True)

    # Aggressive cleanup removed for multi-user support
    # try:
    #     cleanup_all_except(PROCESSED_DIR, session_id)
    # except Exception as e:
    #     print(f"Warning: Aggressive cleanup failed: {e}")

    # Triggered Cleanup: Remove old files (> 24h) at the start of a new process
    try:
        cleanup_old_files(PROCESSED_DIR, max_age_minutes=1440)
    except Exception as e:
        print(f"Warning: Triggered cleanup failed: {e}")

    # Initialize status
    processing_status[session_id] = {
        "status": "uploading",
        "total_files": len(files),
        "processed_count": 0,
        "current_file": "",
        "error": None
    }
    jobs.register_job(user_id, session_id)

    file_data_list = []
    folder_names = []   # folder of each PDF, in upload order (used for the final ordering)
    used_names = set()

    try:
        for file in files:
            if not (file.filename or "").lower().endswith(".pdf"):
                continue 
            
            # Create sub-directory for this file (sanitised: the client controls the file name)
            safe_filename = safe_folder_name(file.filename, used_names)
            folder_names.append(safe_filename)
            file_subdir = os.path.join(session_dir, safe_filename)
            os.makedirs(file_subdir, exist_ok=True)

            # Save uploaded PDF
            pdf_path = os.path.join(file_subdir, "input.pdf")
            with open(pdf_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            
            file_data_list.append({
                "filename": file.filename,
                "pdf_path": pdf_path,
                "file_subdir": file_subdir
            })

        # Save order of files
        with open(os.path.join(session_dir, "order.json"), "w") as f:
            json.dump(folder_names, f)

        if not file_data_list:
            raise ValueError("No PDF files were found in the upload.")

        # Trigger background task
        background_tasks.add_task(process_files_background, session_id, file_data_list, user_id)

    except Exception as e:
        processing_status[session_id]["status"] = "error"
        processing_status[session_id]["error"] = str(e)
        jobs.release_job(user_id, session_id)
        set_status(db, user_id, "active")
        raise HTTPException(status_code=500, detail=f"Upload failed: {str(e)}")

    return {"session_id": session_id, "message": "Upload successful, processing started"}

@app.get("/status/{session_id}")
async def get_status(session_id: str):
    status = processing_status.get(session_id)
    if not status:
        raise HTTPException(status_code=404, detail="Session not found")
    return status

@app.get("/download/{session_id}")
def download_results(session_id: str):
    session_dir = os.path.join(PROCESSED_DIR, session_id)
    zip_path = os.path.join(session_dir, "results.zip")

    if not os.path.exists(zip_path):
        raise HTTPException(status_code=404, detail="File not found or expired")

    # If download starts, maybe update status to 'downloading' to track courtesy time?
    # But this is a GET request, might happen multiple times.
    # We can update heartbeat here too?
    # Let's rely on the frontend heartbeat loop.
    
    return FileResponse(zip_path, media_type="application/zip", filename="ocr_results.zip")

# --- Model Management Proxies ---
MODEL_SERVER_URL_BASE = "http://localhost:8002"

@app.get("/models")
def get_models_proxy():
    try:
        resp = requests.get(f"{MODEL_SERVER_URL_BASE}/models", timeout=30)
        return resp.json()
    except Exception as e:
        print(f"PROXY ERROR: Failed to connect to Model Server at {MODEL_SERVER_URL_BASE}/models. Error: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching models: {e}")

class LoadModelProxyRequest(BaseModel):
    model_id: str

@app.post("/load_model")
def load_model_proxy(request: LoadModelProxyRequest, x_token: str = Header(None), db: Session = Depends(get_db)):
    user_id = verify_token(x_token)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid token")

    # Check Queue Status
    q_status = get_user_position(db, user_id)
    if q_status["position"] != 0:
         raise HTTPException(status_code=403, detail="No es tu turno. Por favor espera en la cola.")
    # The model cannot be swapped under a running job
    if jobs.is_running(user_id):
        raise HTTPException(status_code=409, detail="No se puede cambiar de modelo mientras hay un procesamiento en curso.")
    try:
        # Refresh activity timer
        set_status(db, user_id, "active")

        # Use model_dump() for Pydantic v2 compatibility
        resp = requests.post(f"{MODEL_SERVER_URL_BASE}/load_model", json=request.model_dump(), timeout=900)
        if resp.status_code != 200:
             raise HTTPException(status_code=resp.status_code, detail=resp.json().get('detail', 'Error loading model'))
        return resp.json()
    except requests.exceptions.RequestException as e:
         raise HTTPException(status_code=500, detail=f"Error communicating with model server: {e}")


# Serve Frontend
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse

frontend_dist = os.path.join(os.path.dirname(BASE_DIR), "frontend", "dist")

if os.path.exists(frontend_dist):
    app.mount("/assets", StaticFiles(directory=os.path.join(frontend_dist, "assets")), name="assets")
    app.mount("/icons", StaticFiles(directory=os.path.join(frontend_dist, "icons")), name="icons")

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        if full_path.startswith("api") or full_path.startswith("upload") or full_path.startswith("download"):
             raise HTTPException(status_code=404, detail="Not Found")
        
        # Check if file exists in dist (e.g. favicon.ico, vite.svg)
        file_path = os.path.join(frontend_dist, full_path)
        if os.path.exists(file_path) and os.path.isfile(file_path):
            return FileResponse(file_path)
            
        # Fallback to index.html for React Router
        return FileResponse(os.path.join(frontend_dist, "index.html"))
else:
    print("Frontend build not found. Run 'npm run build' in frontend directory.")

if __name__ == "__main__":
    # Only Caddy (same host) needs to reach this app: listen on loopback
    uvicorn.run(app, host=os.environ.get("APP_HOST", "127.0.0.1"), port=8003)
