import os
import gc
import re
import time
import base64
import asyncio
import requests
import uvicorn
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List
from PIL import Image
# torch / unsloth are imported only when an Unsloth model is actually loaded: with only Ollama models
# enabled this server never touches the GPU by itself (see "enabled" in models.json)

app = FastAPI()

import json

# Global model variables
model = None
processor = None
device = None
current_model_id = None
current_backend = None  # "unsloth" | "ollama"

# Constants
WORK_DIR = "/workspace/work"
MODELS_CONFIG_PATH = f"{WORK_DIR}/models.json"
PROCESSED_DIR = f"{WORK_DIR}/backend/processed"

# Ollama (the container runs with --network host, so the host's Ollama is on localhost)
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_REQUEST_TIMEOUT = 600

# Only the SoldOCR app (same host) talks to this server: listen on loopback only
MODEL_SERVER_HOST = os.environ.get("MODEL_SERVER_HOST", "127.0.0.1")

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

def resolve_session_image(session_id, filename):
    """
    Path of an image inside PROCESSED_DIR/<session_id>/..., or None if the session id is not a plain id
    or the file name would escape the session folder ('../', absolute paths, symlinks).
    """
    if not SESSION_ID_RE.match(session_id or ""):
        raise HTTPException(status_code=400, detail="Invalid session id")
    session_dir = os.path.realpath(os.path.join(PROCESSED_DIR, session_id))
    path = os.path.realpath(os.path.join(session_dir, filename))
    if not path.startswith(session_dir + os.sep):
        print(f"Rejected image path outside the session folder: {filename!r}")
        return None
    return path

def load_models_config():
    try:
        with open(MODELS_CONFIG_PATH, 'r') as f:
            return json.load(f)
    except Exception as e:
        print(f"Error loading models config: {e}")
        return []

def enabled_models():
    """Models offered to the web. A model with "enabled": false stays in models.json but cannot be selected or loaded."""
    return [m for m in load_models_config() if m.get('enabled', True)]

def get_model_config(model_id):
    for m in enabled_models():
        if m['id'] == model_id:
            return m
    return None

def default_model_config():
    models = enabled_models()
    return next((m for m in models if m.get('default')), models[0] if models else None)

@app.on_event("startup")
async def startup_event():
    print("Starting Model Server...")
    asyncio.create_task(load_default_model_with_retry())

async def load_default_model_with_retry():
    """Loads the default model; if it cannot be loaded yet (e.g. Ollama still starting after a boot) it keeps trying."""
    while True:
        default_model = default_model_config()
        if not default_model:
            print("No enabled models found in configuration.")
            return
        if current_model_id is not None:
            return
        try:
            await load_model_logic(default_model['id'])
            return
        except Exception as e:
            print(f"Could not load the default model yet ({getattr(e, 'detail', e)}); retrying in 15 s...")
            await asyncio.sleep(15)

def free_unsloth_model():
    """Releases the Unsloth model from GPU memory."""
    global model, processor, device
    if model is not None:
        import torch
        model = None
        processor = None
        device = None
        gc.collect()
        torch.cuda.empty_cache()
        print("Unsloth model unloaded.")

def ollama_unload_all(wait_seconds=30, keep=()):
    """
    Evicts every model Ollama keeps in memory (by default it keeps them 5 min after
    the last request) and waits until the VRAM is actually released. This avoids an
    OOM when an Unsloth model is loaded right after using an Ollama one.
    Models listed in `keep` are left loaded (see "unload_on_switch_away" in models.json).
    """
    try:
        resp = requests.get(f"{OLLAMA_BASE_URL}/api/ps", timeout=10)
        resp.raise_for_status()
        loaded = [m.get("name") or m.get("model") for m in resp.json().get("models", [])]
        loaded = [n for n in loaded if n not in keep]
    except requests.exceptions.RequestException as e:
        # Ollama not running -> nothing of it is in memory
        print(f"Ollama not reachable while unloading ({e}); assuming nothing loaded.")
        return

    if not loaded:
        return

    for name in loaded:
        print(f"Unloading Ollama model {name}...")
        try:
            requests.post(f"{OLLAMA_BASE_URL}/api/generate",
                          json={"model": name, "keep_alive": 0}, timeout=60)
        except requests.exceptions.RequestException as e:
            print(f"Error unloading Ollama model {name}: {e}")

    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        try:
            still = [m for m in requests.get(f"{OLLAMA_BASE_URL}/api/ps", timeout=10).json().get("models", [])
                     if (m.get("name") or m.get("model")) in loaded]
        except requests.exceptions.RequestException:
            return
        if not still:
            print("Ollama models unloaded.")
            return
        time.sleep(0.5)
    print("Warning: Ollama models still loaded after waiting.")

def ollama_load(config):
    """Checks the model exists in Ollama and preloads it (no generation)."""
    name = config["ollama_model"]
    try:
        tags = requests.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=10)
        tags.raise_for_status()
    except requests.exceptions.RequestException as e:
        raise RuntimeError(f"Ollama is not reachable at {OLLAMA_BASE_URL}: {e}")
    available = [m.get("name") or m.get("model") for m in tags.json().get("models", [])]
    if name not in available:
        raise RuntimeError(f"Model '{name}' is not installed in Ollama (ollama pull {name})")

    options = config.get("ollama_options", {})
    preload = {"model": name, "keep_alive": "5m"}
    if "num_ctx" in options:
        preload["options"] = {"num_ctx": options["num_ctx"]}  # same ctx -> no reload at first request
    resp = requests.post(f"{OLLAMA_BASE_URL}/api/generate", json=preload, timeout=OLLAMA_REQUEST_TIMEOUT)
    resp.raise_for_status()

async def load_model_logic(model_id):
    global model, processor, device, current_model_id, current_backend

    config = get_model_config(model_id)
    if not config:
        raise HTTPException(status_code=404, detail="Model not found")
    backend = config.get("backend", "unsloth")

    if current_model_id == model_id and (model is not None or backend == "ollama"):
        return {"status": "already_loaded", "model_id": model_id}

    print(f"Loading model: {config['name']} ({model_id}) [{backend}]...")

    if backend == "ollama":
        # Free the GPU of the Unsloth model first, Ollama needs the VRAM
        free_unsloth_model()
        current_model_id = None
        current_backend = None
        try:
            await asyncio.to_thread(ollama_load, config)
        except Exception as e:
            print(f"Error loading Ollama model {model_id}: {e}")
            raise HTTPException(status_code=500, detail=f"Failed to load model: {str(e)}")
        current_model_id = model_id
        current_backend = "ollama"
        print(f"Ollama model {model_id} ready.")
        return {"status": "success", "model_id": model_id}

    # Unsloth model: first make sure Ollama is not holding VRAM, and free the previous model
    # Ollama models with "unload_on_switch_away": false stay loaded (e.g. the one shared with LLI-MT)
    keep = {m["ollama_model"] for m in load_models_config()
            if m.get("backend") == "ollama" and m.get("unload_on_switch_away", True) is False}
    await asyncio.to_thread(ollama_unload_all, 30, keep)
    free_unsloth_model()
    current_model_id = None
    current_backend = None

    try:
        from unsloth import FastVisionModel  # heavy import, only needed for Unsloth models
        model, processor = FastVisionModel.from_pretrained(
            model_name=config['path'],
            load_in_4bit=True,
        )
        model.eval()
        device = model.device
        current_model_id = model_id
        current_backend = "unsloth"
        print(f"Model {model_id} Loaded Successfully.")
        return {"status": "success", "model_id": model_id}
    except Exception as e:
        print(f"Error loading model {model_id}: {e}")
        model = None
        processor = None
        current_model_id = None # Reset on failure
        raise HTTPException(status_code=500, detail=f"Failed to load model: {str(e)}")

@app.get("/models")
async def list_models():
    models = enabled_models()
    return {
        "models": models,
        "current_model_id": current_model_id
    }

class LoadModelRequest(BaseModel):
    model_id: str

@app.post("/load_model")
async def load_model_endpoint(request: LoadModelRequest):
    return await load_model_logic(request.model_id)


class InferenceRequest(BaseModel):
    session_id: str
    image_filenames: List[str]

def read_prompt_file(rel_path):
    with open(os.path.join(WORK_DIR, rel_path), "r", encoding="utf-8") as f:
        return f.read()

def extract_thinking_and_prediction(raw_text, native_thinking=""):
    """Same cleanup as the reference script: separates the model's thinking from the transcription."""
    thinking = native_thinking.strip() if native_thinking else ""
    prediction = raw_text.strip() if raw_text else ""

    if "<|channel>thought" in prediction:
        match = re.search(r"<\|channel>thought\s*(.*?)\s*(?:<\|channel>text|<channel\|>|<\|channel>call|$)", prediction, re.DOTALL)
        if match:
            if not thinking:
                thinking = match.group(1).strip()
            prediction = re.sub(r"<\|channel>thought\s*.*?\s*(?:<\|channel>text|<channel\|>|<\|channel>call|$)", "", prediction, flags=re.DOTALL).strip()

    if "<think>" in prediction or "<|think|>" in prediction:
        match = re.search(r"(?:<think>|<\|think\|>)\s*(.*?)\s*(?:</think>|<\|/think\|>|$)", prediction, re.DOTALL)
        if match:
            if not thinking:
                thinking = match.group(1).strip()
            prediction = re.sub(r"(?:<think>|<\|think\|>)\s*.*?\s*(?:</think>|<\|/think\|>|$)", "", prediction, flags=re.DOTALL).strip()

    prediction = re.sub(r"<\|.*?\|>", "", prediction).strip()
    prediction = re.sub(r"<channel\|>", "", prediction).strip()
    return prediction, thinking

def ollama_ocr_image(img_path, config, system_prompt, user_prompt):
    """Sends one raw image (no resizing/padding) to Ollama and returns the cleaned transcription."""
    with open(img_path, "rb") as f_img:
        img_b64 = base64.b64encode(f_img.read()).decode("utf-8")

    payload = {
        "model": config["ollama_model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt, "images": [img_b64]},
        ],
        "stream": False,
        "options": config.get("ollama_options", {}),
    }
    resp = requests.post(f"{OLLAMA_BASE_URL}/api/chat", json=payload, timeout=OLLAMA_REQUEST_TIMEOUT)
    resp.raise_for_status()
    message_obj = resp.json().get("message", {})
    raw_content = (message_obj.get("content") or "").strip()
    native_thinking = (message_obj.get("thinking") or message_obj.get("reasoning") or "").strip()
    prediction, _thinking = extract_thinking_and_prediction(raw_content, native_thinking)
    return prediction

async def run_ollama_inference(request: InferenceRequest):
    config = get_model_config(current_model_id)
    system_prompt = read_prompt_file(config["system_prompt_file"])
    user_prompt = read_prompt_file(config["user_prompt_file"]).strip()
    if config.get("thinking", True) is False:
        system_prompt = system_prompt.replace("<|think|>", "")   # no reasoning: much faster per page
    session_dir = os.path.join(PROCESSED_DIR, request.session_id)
    generated_files = []

    print(f"Processing session {request.session_id} with {len(request.image_filenames)} images (Ollama {config['ollama_model']}).")

    for filename in request.image_filenames:
        img_path = resolve_session_image(request.session_id, filename)
        if img_path is None or not os.path.exists(img_path):
            print(f"Image not found: {img_path}")
            continue
        try:
            # Blocking HTTP call (can take minutes) -> thread, keeps the event loop free
            text = await asyncio.to_thread(ollama_ocr_image, img_path, config, system_prompt, user_prompt)
            generated_files.append({"filename": filename, "text": text})
            print(f"Processed {filename}")
        except Exception as e:
            print(f"Error processing {filename}: {e}")
            continue

    return {"results": generated_files}

@app.post("/inference")
async def run_inference_endpoint(request: InferenceRequest):
    global model, processor, device

    # Nothing loaded (e.g. Ollama was not ready at startup): load the default model now
    if current_backend is None and model is None:
        default_model = default_model_config()
        if default_model:
            await load_model_logic(default_model['id'])

    if current_backend == "ollama":
        return await run_ollama_inference(request)

    if model is None:
        raise HTTPException(status_code=500, detail="Model not loaded")

    session_dir = os.path.join(PROCESSED_DIR, request.session_id)
    generated_files = []

    SYSTEM_PROMPT = """Eres un experto en OCR especializado en documentos antiguos.
Estás analizando escaneos de un libro antiguo con potencialmente baja calidad.

INSTRUCCIONES:

    Extrae TODO el texto exactamente como aparece.

    No corrijas, interpretes o modifiques el texto de ninguna manera.

    Devuelve SOLO el texto en crudo, sin añadir comentarios ni formato.

    No te inventes contenido que no esté presente en la imagen.

La salida debe ser EXACTAMENTE el texto reconocido, sin añadir nada más.
"""
    instruction = "Realiza OCR en este documento."

    print(f"Processing session {request.session_id} with {len(request.image_filenames)} images.")

    for filename in request.image_filenames:
        # Construct path. Filename is likely "page_1.png"
        # The structure is session_dir/filename_no_ext/filename ??
        # Let's check how ocr_service saves them.
        # ocr_service: output_path = os.path.join(output_dir, output_filename)
        # output_dir is passed to it.
        # In main.py: file_subdir = os.path.join(session_dir, safe_filename)
        # convert_pdf_to_images(pdf_path, file_subdir)
        # So images are in: session_dir/safe_filename/page_X.png
        
        # We need to find the image. 
        # The request should probably pass the relative path from PROCESSED_DIR.
        # Let's assume request.image_filenames contains relative paths like "doc1/page_1.png"
        
        img_path = resolve_session_image(request.session_id, filename)
        if img_path is None:
            continue

        if not os.path.exists(img_path):
            print(f"Image not found: {img_path}")
            # Debug: List contents of the parent directory
            parent_dir = os.path.dirname(img_path)
            if os.path.exists(parent_dir):
                print(f"Contents of {parent_dir}: {os.listdir(parent_dir)}")
            else:
                print(f"Parent directory does not exist: {parent_dir}")
                # Check grand-parent
                grand_parent = os.path.dirname(parent_dir)
                if os.path.exists(grand_parent):
                    print(f"Contents of {grand_parent}: {os.listdir(grand_parent)}")
            continue

        try:
            image = Image.open(img_path).convert("RGB")
            
            messages = [
                {
                    "role": "system",
                    "content": [{"type": "text", "text": SYSTEM_PROMPT}],
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": instruction},
                        {"type": "image"},
                    ],
                },
            ]

            input_text = processor.apply_chat_template(messages, add_generation_prompt=True)
            inputs = processor(
                image,
                input_text,
                add_special_tokens=False,
                return_tensors="pt",
            ).to(device)

            output = model.generate(
                **inputs,
                max_new_tokens=2048,
                eos_token_id=processor.tokenizer.eos_token_id,
                pad_token_id=processor.tokenizer.pad_token_id,
                use_cache=True,
                temperature=0.0,
                top_p=1.0,
                top_k=0,
                do_sample=False,
                repetition_penalty=1.01,
                return_dict_in_generate=True,
            )

            generated_ids = output.sequences[:, inputs["input_ids"].shape[1]:]
            generated_text = processor.tokenizer.decode(generated_ids[0], skip_special_tokens=True)

            # Return text instead of saving
            generated_files.append({
                "filename": filename,
                "text": generated_text
            })
            print(f"Processed {filename}")

        except Exception as e:
            print(f"Error processing {filename}: {e}")
            continue

    return {"results": generated_files}

if __name__ == "__main__":
    uvicorn.run(app, host=MODEL_SERVER_HOST, port=8002)
