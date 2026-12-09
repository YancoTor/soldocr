import os
import shutil
import zipfile
import time
from datetime import datetime, timedelta
import json
import threading

def create_zip_bundle(session_dir, output_zip_path):
    """
    Creates a zip file containing:
    - Global concatenated text (global_full_text.txt)
    - Folders for each PDF containing their pages and individual full text.
    """
    
    global_full_text_path = os.path.join(session_dir, "global_full_text.txt")
    global_text_content = []

    # Iterate over each PDF folder in the session directory
    # We assume session_dir contains folders like "pdf_name/"
    # and maybe some other files we should ignore if they are not directories
    
    subdirs = [d for d in os.listdir(session_dir) if os.path.isdir(os.path.join(session_dir, d))]
    
    # Try to load order.json
    order_path = os.path.join(session_dir, "order.json")
    if os.path.exists(order_path):
        try:
            with open(order_path, "r") as f:
                order_list = json.load(f)
            
            # Sort subdirs based on order_list
            # Create a map for O(1) lookup or just sort
            # Note: subdirs might contain things not in order_list if something went wrong, or vice versa
            # We prioritize order_list, then append anything else sorted alphabetically
            
            ordered_subdirs = []
            for name in order_list:
                if name in subdirs:
                    ordered_subdirs.append(name)
            
            remaining = sorted([d for d in subdirs if d not in ordered_subdirs])
            subdirs = ordered_subdirs + remaining
            
        except Exception as e:
            print(f"Error reading order.json: {e}")
            subdirs.sort()
    else:
        subdirs.sort()
    
    for subdir in subdirs:
        subdir_path = os.path.join(session_dir, subdir)
        
        # 1. Create concatenated text for this specific PDF
        pdf_full_text_path = os.path.join(subdir_path, "full_text.txt")
        txt_files = sorted([f for f in os.listdir(subdir_path) if f.endswith(".txt") and f != "full_text.txt"], 
                           key=lambda x: int(x.split('_')[1].split('.')[0])) # Sort by page number
        
        pdf_text_content = []
        with open(pdf_full_text_path, "w", encoding="utf-8") as outfile:
            for fname in txt_files:
                with open(os.path.join(subdir_path, fname), "r", encoding="utf-8") as infile:
                    content = infile.read()
                    
                    # Extract page number from filename (page_X.txt)
                    try:
                        page_num = fname.split('_')[1].split('.')[0]
                    except IndexError:
                        page_num = "?"

                    header = f"--- {subdir}, page {page_num} ---\n"
                    
                    outfile.write(header)
                    outfile.write(content)
                    outfile.write("\n\n")
                    
                    pdf_text_content.append(header + content)
        
        # Add to global content
        global_text_content.append(f"--- START OF {subdir} ---")
        global_text_content.extend(pdf_text_content)
        global_text_content.append(f"--- END OF {subdir} ---\n\n")

    # 2. Create global concatenated text file
    with open(global_full_text_path, "w", encoding="utf-8") as global_outfile:
        global_outfile.write("\n".join(global_text_content))

    # 3. Zip everything
    with zipfile.ZipFile(output_zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        # Add global text
        zipf.write(global_full_text_path, "global_full_text.txt")
        
        # Add each folder
        for subdir in subdirs:
            subdir_path = os.path.join(session_dir, subdir)
            for root, dirs, files in os.walk(subdir_path):
                for file in files:
                    # Filter out input.pdf and intermediate images (.png)
                    if file.lower().endswith('.pdf') or file.lower().endswith('.png'):
                        continue
                        
                    file_path = os.path.join(root, file)
                    # Calculate relative path for zip
                    arcname = os.path.relpath(file_path, session_dir)
                    zipf.write(file_path, arcname)

    return output_zip_path

def cleanup_old_files(base_dir, max_age_minutes=30):
    """Deletes subdirectories in base_dir older than max_age_minutes."""
    print(f"Running cleanup on {base_dir}...")
    now = time.time()
    cutoff = now - (max_age_minutes * 60)

    for item in os.listdir(base_dir):
        item_path = os.path.join(base_dir, item)
        if os.path.isdir(item_path):
            # Check modification time
            mtime = os.path.getmtime(item_path)
            if mtime < cutoff:
                try:
                    shutil.rmtree(item_path)
                    print(f"Deleted old directory: {item_path}")
                except Exception as e:
                    print(f"Error deleting {item_path}: {e}")

def cleanup_all_except(base_dir, keep_session_id):
    """Deletes all subdirectories in base_dir except the one matching keep_session_id."""
    print(f"Running aggressive cleanup on {base_dir}, keeping {keep_session_id}...")
    for item in os.listdir(base_dir):
        if item == keep_session_id:
            continue
            
        item_path = os.path.join(base_dir, item)
        if os.path.isdir(item_path):
            try:
                shutil.rmtree(item_path)
                print(f"Deleted directory: {item_path}")
            except Exception as e:
                print(f"Error deleting {item_path}: {e}")

def start_cleanup_scheduler(base_dir, interval_minutes=60):
    """Starts a background thread to run cleanup periodically."""
    def run_scheduler():
        while True:
            cleanup_old_files(base_dir, max_age_minutes=1440) # 24 hours retention
            time.sleep(interval_minutes * 60)

    thread = threading.Thread(target=run_scheduler, daemon=True)
    thread.start()
