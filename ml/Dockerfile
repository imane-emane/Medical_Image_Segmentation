FROM python:3.11-slim

WORKDIR /app

RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu

COPY ml_service/requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

COPY ml_service/ ./ml_service/
COPY weights/ ./weights/

WORKDIR /app/ml_service

ENV MODEL_PATH=/app/weights/best_final_model.pth
ENV MODEL_INFO=/app/weights/final_model_info.json

EXPOSE 8001

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001"]
