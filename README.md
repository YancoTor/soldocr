<p align="center">
  <img src="frontend/public/icons/soldocr_small.png" alt="SoldOCR logo" width="220" />
</p>

<h1 align="center">SoldOCR</h1>

<p align="center">
  <strong>Self-hostable web application for OCR of historical Spanish documents on modest consumer GPUs.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Frontend-React%20%2B%20Vite-61DAFB?logo=react&logoColor=black" alt="React + Vite" />
  <img src="https://img.shields.io/badge/Inference-Ollama%20%2F%20Unsloth-111111" alt="Ollama / Unsloth" />
  <img src="https://img.shields.io/badge/GPU-11%20GB%20VRAM%20(RTX%202080%20Ti)-76B900?logo=nvidia&logoColor=white" alt="11GB VRAM GPU" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-CC%20BY--NC%204.0-lightgrey.svg" alt="License: CC BY-NC 4.0" /></a>
  <a href="https://doi.org/10.5281/zenodo.25013313"><img src="https://zenodo.org/badge/DOI/10.5281/zenodo.25013313.svg" alt="DOI" /></a>
</p>

---

## Overview

**SoldOCR** is a multi-user web application designed to transcribe historical Spanish PDF documents using vision-language models—without requiring end users to install software or write code. It was developed within the **[GRESEL-UNED](https://gresel-uned.hypotheses.org/gresel-uned)** project and hosted at the **[Laboratorio de Lingüística Informática (LLI-UAM)](http://www.lllf.uam.es/es/)**.

A live beta instance is hosted at [https://leptis.lllf.uam.es/soldocr/](https://leptis.lllf.uam.es/soldocr/), currently restricted to registered users. Because public access is limited—and to ensure full reproducibility alongside the accompanying thesis—this repository provides everything needed to **deploy and replicate SoldOCR on your own hardware**.

### Built for Modest Hardware

SoldOCR is specifically engineered to run reliably on **low-resource GPU hardware**:

- Runs comfortably on an **11 GB VRAM GPU** (such as an **NVIDIA RTX 2080 Ti**), which is the exact hardware powering the production instance.
- Uses **4-bit quantized Gemma 4 E4B** (`gemma4:e4b-it-q4_K_M`) served through **Ollama** in zero-shot mode—no fine-tuning or multi-GPU cluster required.
- In production, the same single RTX 2080 Ti and shared Ollama model instance simultaneously serve SoldOCR alongside two additional NLP services (*El RAG de Don Quijote* and *LLI-MT*) with up to 4 parallel requests.

---

## Features

- **Drag-and-Drop Multi-PDF Upload:** Upload one or multiple PDFs directly from the browser.
- **Lazy Page-by-Page Processing:** Pages are rendered sequentially on demand (no layout analysis step) and transcribed one at a time (~20–30 seconds per page on an RTX 2080 Ti), keeping disk and memory footprints minimal.
- **Structured ZIP Export:** Results are downloaded automatically as a single `.zip` archive containing:
  - One folder per uploaded PDF with individual per-page transcriptions (`page_1.txt`, `page_2.txt`, …) and a combined `full_text.txt`.
  - A root `global_full_text.txt` concatenating the transcriptions of all uploaded documents in order.
- **Multi-User Auth & Strict FIFO Queue:** Designed for shared single-GPU deployments:
  - Only one OCR job runs at a time; additional users wait in a fair FIFO queue.
  - Active users have **5 minutes** to upload files if others are waiting (**10 minutes** if the queue is empty).
  - Jobs continue running on the server even if the browser tab is closed or disconnected.
  - After completion, users have **5 minutes** to download/recover their results, submit another batch, or log out before files are automatically cleaned up.
  - Running jobs can be cancelled directly from the interface.
- **Pluggable Model Backends:** Serves zero-shot vision models via **Ollama** by default, while retaining support for locally fine-tuned models via **Unsloth** (configured through [`models.json`](models.json)).

---

## Architecture

```text
Browser ──► Reverse Proxy (Caddy, optional)
                 │  /soldocr/* -> localhost:8003
                 ▼
         ┌─────────────────────────────┐
         │  soldocr-app (:8003)        │  FastAPI + React/Vite static UI
         │  Auth, FIFO Queue (SQLite), │  PyMuPDF rendering, ZIP packaging
         │  Job lifecycle & cleanup    │
         └──────────────┬──────────────┘
                        │  HTTP (127.0.0.1:8002)
                        ▼
         ┌─────────────────────────────┐
         │  model_server.py (:8002)    │  Model routing & prompt handling
         └──────────────┬──────────────┘
                        │
           ┌────────────┴────────────┐
           ▼                         ▼
     Ollama (:11434)          Local Unsloth GPU
  (default: Gemma 4 E4B)     (optional fine-tuned)
```

---

## Default OCR Model & Configuration

By default, [`models.json`](models.json) enables **Gemma 4 E4B** (`gemma4:e4b-it-q4_K_M`) via Ollama:

| Setting | Value | Notes |
| --- | --- | --- |
| Model | `gemma4:e4b-it-q4_K_M` | 4-bit quantized via Ollama (fits easily in 11 GB VRAM) |
| Mode | Zero-shot, thinking enabled | `<\|think\|>` channel stripped automatically before saving output |
| Page rendering | Raw PNG at `300 DPI` | No resizing or padding (`raw_hq` mode) |
| Decoding | `temperature=1.0`, `top_p=0.95`, `top_k=64`, `repeat_penalty=1.0` | Google's recommended settings |
| Context / Output | `num_ctx=32768`, `num_predict=32768` | Accommodates dense historical pages + reasoning tokens |
| Prompts | [`backend/prompts/gemma4_ollama_system.txt`](backend/prompts/gemma4_ollama_system.txt) & [`gemma4_ollama_user.txt`](backend/prompts/gemma4_ollama_user.txt) | Tailored for faithful historical Spanish transcription (original spelling, line breaks, `¬` hyphenation, schemas/indexes, watermark exclusion) |

> **Speed vs. Quality Trade-offs:** Two defaults prioritize practical turnaround time on modest GPUs: rendering pages at **300 DPI** rather than 600 DPI, and running the **4-bit** quantization rather than 8-bit (which fits in 11 GB VRAM on an RTX 2080 Ti but runs roughly **2.3× slower** per page). Both can be adjusted in [`models.json`](models.json).

---

## Getting Started (Self-Hosting)

### Prerequisites

- Linux host with **Docker** installed
- An **NVIDIA GPU** with at least **11 GB VRAM** (e.g. RTX 2080 Ti, RTX 3060 12 GB, or newer) and NVIDIA drivers / [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
- **[Ollama](https://ollama.com/)** running on the host (listening on `http://localhost:11434`)
- *(Optional)* **[Caddy](https://caddyserver.com/)** or another reverse proxy for HTTPS and `/soldocr/` path routing

### 1. Clone the repository & pull the model

```bash
git clone https://github.com/YancoTor/soldocr.git
cd soldocr

ollama pull gemma4:e4b-it-q4_K_M
```

### 2. Start the model server

The model server exposes the internal inference API on `127.0.0.1:8002` and connects to your host's Ollama instance:

```bash
make run-unsloth
make see-unsloth   # verify that gemma4-4b loads cleanly
```

*(When only Ollama models are enabled in `models.json`, `model_server.py` delegates all GPU work to Ollama without loading PyTorch/Unsloth into VRAM.)*

### 3. Build and launch the web application

```bash
make rebuild-ocr
make run-ocr
make see-ocr       # verify the FastAPI backend is listening on 127.0.0.1:8003
```

`make run-ocr` runs the container in a hardened configuration (non-root user matching your UID/GID, `--cap-drop ALL`, `no-new-privileges`, memory and PID limits) and persists the SQLite database in `soldocr_data/` and temporary job artifacts in `backend/processed/`.

### 4. Create your first user

```bash
make add-user USER=admin PASS=your_secure_password
```

### 5. Expose the interface (Reverse Proxy)

The frontend is built with Vite's base path set to `/soldocr/` (see [`frontend/vite.config.js`](frontend/vite.config.js)).

To serve it behind **Caddy**, copy [`Caddyfile.example`](Caddyfile.example) to `Caddyfile`, replace `example.com` with your domain, and reload Caddy:

```caddyfile
example.com {
    redir /soldocr /soldocr/

    handle_path /soldocr/* {
        reverse_proxy localhost:8003
    }
}
```

> **Accessing locally without a reverse proxy?** If you want to serve SoldOCR directly at `http://localhost:8003/` instead of `/soldocr/`, change `base: '/soldocr/'` to `base: '/'` in [`frontend/vite.config.js`](frontend/vite.config.js) before running `make rebuild-ocr`.

---

## Managing Users & Services

All common operations are available through the [`Makefile`](Makefile):

```bash
# User management
make add-user USER=<username> PASS=<password>
make list-users
make reset-pass USER=<username> PASS=<new_password>
make delete-user USER=<username>

# Web app container (port 8003)
make rebuild-ocr
make run-ocr
make see-ocr
make stop-ocr
make restart-ocr

# Model server container (port 8002)
make run-unsloth
make see-unsloth
make stop-unsloth
make restart-unsloth
```

---

## Customizing Models & Prompts

Edit [`models.json`](models.json) to add, swap, or tune models:

- **Use another Ollama vision model** (e.g., 8-bit quantization or a larger Gemma model on a bigger GPU): add or edit an entry with `"backend": "ollama"`, `"ollama_model": "<tag>"`, `"image_dpi": 300` (or `600`), and `"enabled": true`.
- **Disable thinking for faster throughput:** add `"thinking": false` to an Ollama model entry in `models.json`.
- **Use locally fine-tuned Unsloth models:** place the model weights under the workspace directory, set `"path": "/workspace/work/<model-folder>"` (without `"backend": "ollama"`), and set `"enabled": true`. `model_server.py` automatically evicts Ollama models from VRAM before loading an Unsloth model so they do not compete for GPU memory.
- **Adjust transcription rules:** edit [`backend/prompts/gemma4_ollama_system.txt`](backend/prompts/gemma4_ollama_system.txt) and [`backend/prompts/gemma4_ollama_user.txt`](backend/prompts/gemma4_ollama_user.txt) to adapt formatting conventions to your corpus.

---

## Repository Structure

```text
.
├── backend/
│   ├── main.py                # FastAPI web app, API endpoints & SPA serving (port 8003)
│   ├── model_server.py        # Inference server bridging Ollama and Unsloth (port 8002)
│   ├── ocr_service.py         # Lazy PDF page rendering (PyMuPDF) & inference client
│   ├── queue_manager.py       # Multi-user FIFO queue & inactivity timeouts
│   ├── jobs.py                # Background job tracking & cancellation
│   ├── file_manager.py        # ZIP bundle assembly & file cleanup
│   ├── auth.py                # Token auth & bcrypt password hashing
│   ├── database.py            # SQLite / SQLAlchemy models (users, queue)
│   ├── manage_users.py        # CLI utility for user administration
│   ├── requirements.txt       # Python dependencies for soldocr-app
│   └── prompts/               # System and user OCR prompts for Gemma 4
├── frontend/                  # React 19 + Vite + Tailwind CSS v4 web interface
├── .zenodo.json               # Zenodo archive metadata (author, supervisor, license)
├── CITATION.cff               # Citation metadata for GitHub ("Cite this repository")
├── Caddyfile.example          # Example Caddy reverse-proxy configuration
├── Dockerfile.app             # Multi-stage Docker build (frontend + FastAPI backend)
├── LICENSE                    # CC BY-NC 4.0 license
├── Makefile                   # Service lifecycle and user management commands
└── models.json                # Available OCR models and inference parameters
```

---

## Credits & Acknowledgments

- **Author:** Yanco Amor Torterolo Orta
- **Supervisor:** Ana García Serrano
- **Research Project:** [GRESEL-UNED](https://gresel-uned.hypotheses.org/gresel-uned)
- **Host Institution:** [Laboratorio de Lingüística Informática (LLI-UAM)](http://www.lllf.uam.es/es/), Universidad Autónoma de Madrid

---

## License

This project is licensed under the **[Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0)](LICENSE)** license. You are free to use, modify, and share it for research and other non-commercial purposes with proper attribution to the author. Commercial use is not permitted without explicit permission.
