"""Mock machine learning service for local development, tests and demos.

It implements exactly the HTTP contract the backend expects from the real ML
service (POST /predict, multipart field `file`) so the backend can be developed
and demonstrated before the model service is ready:

    uvicorn tools.mock_ml_service:app --port 8001
    # or
    python tools/mock_ml_service.py

Response JSON:
    {"mask_png_base64": "...", "area": 12.5, "volume": 40.2,
     "confidence": 0.92, "model_name": "mock-unet-segmenter", "model_version": "0.1.0"}
"""

import base64
import io
import os

import numpy as np
from fastapi import FastAPI, File, Header, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

app = FastAPI(title="Mock ML Segmentation Service", version="0.1.0")

API_KEY = os.getenv("ML_API_KEY")
PIXEL_SIZE_MM = float(os.getenv("PIXEL_SIZE_MM", "0.1"))
SLICE_THICKNESS_MM = float(os.getenv("SLICE_THICKNESS_MM", "0.5"))
MODEL_NAME = "mock-unet-segmenter"
MODEL_VERSION = "0.1.0"


def _otsu_threshold(gray: np.ndarray) -> int:
    histogram = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = gray.size
    sum_total = float(np.dot(np.arange(256), histogram))
    weight_background = 0.0
    sum_background = 0.0
    best_variance = -1.0
    threshold = 127
    for level in range(256):
        weight_background += histogram[level]
        if weight_background == 0:
            continue
        weight_foreground = total - weight_background
        if weight_foreground == 0:
            break
        sum_background += level * histogram[level]
        mean_background = sum_background / weight_background
        mean_foreground = (sum_total - sum_background) / weight_foreground
        variance = weight_background * weight_foreground * (mean_background - mean_foreground) ** 2
        if variance > best_variance:
            best_variance = variance
            threshold = level
    return threshold


@app.get("/health")
def health():
    return {"status": "ok", "model": MODEL_NAME, "version": MODEL_VERSION}


@app.post("/predict")
async def predict(file: UploadFile = File(...), x_api_key: str | None = Header(default=None)):
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail="Invalid API key")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")

    try:
        with Image.open(io.BytesIO(data)) as img:
            gray = np.asarray(img.convert("L"), dtype=np.uint8)
    except (UnidentifiedImageError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Invalid image") from exc

    mask = gray > _otsu_threshold(gray)

    height, width = mask.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[mask] = (255, 50, 50, 220)  # translucent red overlay
    buffer = io.BytesIO()
    Image.fromarray(rgba).save(buffer, format="PNG")

    area = float(mask.sum()) * PIXEL_SIZE_MM * PIXEL_SIZE_MM
    volume = area * SLICE_THICKNESS_MM

    return {
        "mask_png_base64": base64.b64encode(buffer.getvalue()).decode("ascii"),
        "area": round(area, 4),
        "volume": round(volume, 4),
        "confidence": 0.92,
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8001")))