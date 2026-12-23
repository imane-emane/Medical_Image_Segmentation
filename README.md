# ML part: Medical Image Segmentation (Kvasir-SEG)

Model: U-Net with pretrained ResNet34 encoder (PyTorch, segmentation-models-pytorch), 256x256 input.
Test Dice 0.868, IoU 0.801 (100 unseen images).

## Run the ML service
1. Copy `best_final_model.pth` and `final_model_info.json` into `weights/`.
2. `cd ml_service`
3. `pip install -r requirements.txt`
4. `uvicorn app:app --host 0.0.0.0 --port 8001`
5. Test: `python test_service.py some_image.jpg`

## API
- `GET /health`
- `POST /predict` (multipart: `file`; optional form fields `mm_per_pixel`, `threshold`)
  returns `mask_png_base64`, `pixels`, `area`, `percent_of_image`, `width`, `height`.

Environment variables: `MODEL_PATH`, `MODEL_INFO` (defaults point to `../weights/`).

## Retrain
Open `notebooks/medical_image_segmentation_unet_v2.ipynb`, set `DATA_ROOT` to your Kvasir-SEG folder, run all cells.
