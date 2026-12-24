# Build the backend image (run from the backend/ directory)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies first so Docker can cache this layer
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app ./app
COPY tools ./tools

# Uploaded images / masks live here (mount a volume to persist them)
RUN mkdir -p /app/storage/uploads /app/storage/masks
VOLUME ["/app/storage"]

EXPOSE 8000

# One uvicorn process; for multiple workers share the storage volume between them
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]