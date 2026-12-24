"""FastAPI wrapper around the trained segmentation model.

Run:  uvicorn app:app --host 0.0.0.0 --port 8001
Env:  MODEL_PATH  (default ../weights/best_final_model.pth)
      MODEL_INFO  (default ../weights/final_model_info.json)
"""
import base64
import io
import json
import os
import tempfile

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import Image

from model import load_model, predict_image

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.getenv("MODEL_PATH", os.path.join(HERE, "..", "weights", "best_final_model.pth"))
MODEL_INFO = os.getenv("MODEL_INFO", os.path.join(HERE, "..", "weights", "final_model_info.json"))

with open(MODEL_INFO, encoding="utf-8") as f:
    info = json.load(f)

model, normalize = load_model(MODEL_PATH, info["model_kind"])  # loaded once at startup

app = FastAPI(title="Medical Image Segmentation ML Service")


@app.get("/health")
def health():
    return {"status": "ok", "model": info["final_version"], "test_dice": info["test_dice"], "test_iou": info["test_iou"]}


@app.post("/predict")
async def predict(file: UploadFile = File(...), mm_per_pixel: float = Form(1.0), threshold: float = Form(0.5)):
    if not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="Please upload an image file (jpg or png).")
    if mm_per_pixel <= 0 or not 0 < threshold < 1:
        raise HTTPException(status_code=400, detail="mm_per_pixel must be > 0 and threshold between 0 and 1.")
    data = await file.read()
    try:
        Image.open(io.BytesIO(data)).verify()  # check that it is a real image
    except Exception:
        raise HTTPException(status_code=400, detail="The file is not a valid image.")

    suffix = os.path.splitext(file.filename or "")[1] or ".png"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(data)
        path = tmp.name
    try:
        mask, pixels, area = predict_image(model, path, mm_per_pixel=mm_per_pixel, thr=threshold, normalize=normalize)
    finally:
        os.remove(path)

    buf = io.BytesIO()
    Image.fromarray(mask.astype(np.uint8) * 255).save(buf, format="PNG")  # white = polyp
    height, width = mask.shape
    return {
        "mask_png_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
        "pixels": pixels,
        "area": area,
        "percent_of_image": round(100.0 * pixels / (width * height), 3),
        "width": width,
        "height": height,
    }
