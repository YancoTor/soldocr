import os
import fitz  # PyMuPDF
from PIL import Image
from tqdm import tqdm
import requests
import json

# Constants from reference
TARGET_WIDTH = 414
TARGET_HEIGHT = 585

# Model Server URL
MODEL_SERVER_URL = "http://localhost:8002/inference"
MODELS_URL = "http://localhost:8002/models"

# Image preprocessing modes (selected per model through "image_mode" in models.json)
IMAGE_MODE_RESIZED = "resized"  # 414x585 with white padding (Gemma 3 / fine-tuned models)
IMAGE_MODE_RAW_HQ = "raw_hq"    # PDF rendered at high DPI, saved as is (no resize, no padding)
RAW_HQ_DEFAULT_DPI = 300

def get_active_model_config():
    """Returns the models.json entry of the model currently loaded in the model server ({} if unknown)."""
    try:
        data = requests.get(MODELS_URL, timeout=10).json()
        current = data.get("current_model_id")
        for m in data.get("models", []):
            if m.get("id") == current:
                return m
    except Exception as e:
        print(f"Could not get active model config: {e}")
    return {}

def resize_image_with_padding(image, target_width, target_height):
    """Resizes image maintaining aspect ratio and pads with white background."""
    image.thumbnail((target_width, target_height), Image.Resampling.LANCZOS)
    new_image = Image.new("RGB", (target_width, target_height), (255, 255, 255))
    left = (target_width - image.width) // 2
    top = (target_height - image.height) // 2
    new_image.paste(image, (left, top))
    return new_image

def _render_page(page, page_num, output_dir, image_mode, dpi):
    """Renders one PDF page to output_dir/page_N.png according to image_mode and returns the path."""
    # Naming convention: page_1.png, page_2.png, etc.
    output_path = os.path.join(output_dir, f"page_{page_num + 1}.png")

    if image_mode == IMAGE_MODE_RAW_HQ:
        # High-res render saved directly: no resizing, no padding
        pix = page.get_pixmap(dpi=dpi)
        pix.save(output_path)
    else:
        pix = page.get_pixmap(dpi=300)
        image = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        resized_image = resize_image_with_padding(image, TARGET_WIDTH, TARGET_HEIGHT)
        resized_image.save(output_path)
    return output_path

def count_pdf_pages(pdf_path):
    """Number of pages of a PDF (instant, nothing is rendered)."""
    with fitz.open(pdf_path) as pdf_document:
        return len(pdf_document)

def iter_rendered_pages(pdf_path, output_dir, image_mode=IMAGE_MODE_RESIZED, dpi=RAW_HQ_DEFAULT_DPI):
    """
    Lazily renders a PDF: yields (page_number, image_path), converting each page only when the
    caller asks for the next one. This way the first page can be sent to the model right away and
    only one page image at a time has to exist on disk.
    """
    os.makedirs(output_dir, exist_ok=True)
    pdf_document = fitz.open(pdf_path)
    try:
        print(f"Processing PDF: {pdf_path} with {len(pdf_document)} pages (mode={image_mode}, dpi={dpi}).")
        for page_num in range(len(pdf_document)):
            yield page_num + 1, _render_page(pdf_document.load_page(page_num), page_num, output_dir, image_mode, dpi)
    finally:
        pdf_document.close()

def convert_pdf_to_images(pdf_path, output_dir, image_mode=IMAGE_MODE_RESIZED, dpi=RAW_HQ_DEFAULT_DPI):
    """Converts all pages of a PDF to PNG images at once (kept for compatibility; the app renders lazily)."""
    try:
        return [path for _, path in iter_rendered_pages(pdf_path, output_dir, image_mode, dpi)]
    except Exception as e:
        print(f"Error converting PDF: {e}")
        raise e

def run_inference(session_id, image_paths):
    """
    Sends inference request to the Dockerized Model Server.
    image_paths are absolute paths on host. We need to convert them to relative paths 
    from the session directory so the container can find them.
    """
    print(f"Sending inference request for session {session_id} to {MODEL_SERVER_URL}")
    
    # Calculate relative paths
    # Expected structure: .../processed/{session_id}/{doc_name}/page_X.png
    # We want to send: "{doc_name}/page_X.png"
    
    relative_paths = []
    for path in image_paths:
        # Find session_id in path
        if session_id in path:
            # Split by session_id and take the part after it (removing leading slash)
            rel = path.split(session_id)[1].lstrip(os.path.sep)
            relative_paths.append(rel)
        else:
            print(f"Warning: Path {path} does not contain session_id {session_id}")
            continue

    payload = {
        "session_id": session_id,
        "image_filenames": relative_paths
    }

    try:
        response = requests.post(MODEL_SERVER_URL, json=payload)
        response.raise_for_status()
        result = response.json()
        
        results = result.get("results", [])
        generated_file_paths = []
        
        # Write files locally (on host)
        # We need to map back the relative filenames to absolute paths
        # The session_dir is part of the image_paths passed in? 
        # No, image_paths are absolute.
        # We can reconstruct the path.
        
        # We need the base session dir to reconstruct paths?
        # Actually, we can just find the matching image path for the filename.
        # But simpler: we know the structure is session_dir/doc_name/page_X.png
        # And we sent relative paths like "doc_name/page_X.png"
        
        # We need to know where the session dir is.
        # Let's extract it from the first image path.
        if not image_paths:
            return []
            
        # Assuming all images are in the same session
        # path: .../processed/session_id/doc_name/page.png
        # We want to write to .../processed/session_id/doc_name/page.txt
        
        # Let's create a map of relative_path -> absolute_dir
        path_map = {}
        for path in image_paths:
             if session_id in path:
                rel = path.split(session_id)[1].lstrip(os.path.sep) # doc_name/page.png
                abs_dir = os.path.dirname(path)
                path_map[rel] = abs_dir

        for item in results:
            rel_filename = item.get("filename") # doc_name/page.png
            text_content = item.get("text", "")
            
            if rel_filename in path_map:
                output_dir = path_map[rel_filename]
                base_name = os.path.splitext(os.path.basename(rel_filename))[0]
                txt_filename = f"{base_name}.txt"
                output_path = os.path.join(output_dir, txt_filename)
                
                with open(output_path, "w", encoding="utf-8") as f:
                    f.write(text_content)
                
                generated_file_paths.append(output_path)
            else:
                print(f"Warning: Could not find output directory for {rel_filename}")

        return generated_file_paths

    except requests.exceptions.RequestException as e:
        print(f"Error communicating with Model Server: {e}")
        raise Exception(f"Model Server Error: {e}")

