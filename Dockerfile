FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    tesseract-ocr \
    tesseract-ocr-osd \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY . .

# Create necessary directories
RUN mkdir -p uploads chroma_data

# Read one scanned page at a time, to fit hosts with 512 MB. With 2 GB, use 4.
ENV OCR_WORKERS=1 OMP_THREAD_LIMIT=1

# Hosts that choose the port themselves set PORT
EXPOSE 5001

# One worker only: ChromaDB and the PDF lock live inside a single process, so a
# second worker would miss documents uploaded through the first. Threads share both.
CMD exec gunicorn --bind "0.0.0.0:${PORT:-5001}" --workers 1 --threads 8 --timeout 120 server:app
