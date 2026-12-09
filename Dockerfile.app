# Stage 1: Build Frontend
FROM node:18-alpine as frontend-build

WORKDIR /app/frontend

# Copy frontend package files
COPY frontend/package*.json ./

# Install dependencies
RUN npm ci

# Copy frontend source code
COPY frontend ./

# Build the frontend
RUN npm run build

# Stage 2: Runtime Backend
FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
# poppler-utils is required for PDF processing (if using pdf2image, though we use pymupdf which is self-contained, 
# but good to have for other pdf tools if needed. PyMuPDF (fitz) usually bundles its own deps, 
# but let's keep it minimal unless we hit an error. 
# Actually, PyMuPDF wheels are self-contained. 
# We might need libgl1 for opencv if we used it, but we don't.
# We'll install basic utilities just in case.
RUN apt-get update && apt-get install -y \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy backend requirements
COPY backend/requirements.txt ./backend/requirements.txt

# Install Python dependencies
RUN pip install --no-cache-dir -r backend/requirements.txt

# Copy Backend Code
COPY backend /app/backend

# Copy Frontend Build from Stage 1
COPY --from=frontend-build /app/frontend/dist /app/frontend/dist

# Expose port
EXPOSE 8003

# Set working directory to backend
WORKDIR /app/backend

# Run the application
CMD ["python", "main.py"]
