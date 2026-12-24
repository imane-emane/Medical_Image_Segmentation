"""Client that calls the machine learning service and validates its response.

Expected ML service contract
----------------------------
POST {ML_SERVICE_URL}/predict   (multipart/form-data, field `file`)

200 OK JSON:
{
  "mask_png_base64": "<base64 encoded PNG mask>",
  "area": 12.5,              # mm^2
  "volume": 40.2,            # mm^3
  "confidence": 0.93,        # optional, 0..1
  "model_name": "unet",      # optional
  "model_version": "1.0.0"   # optional
}

If the service is unreachable and ML_FALLBACK_ENABLED is true, a simple
threshold segmenter is used so the app keeps working.
"""

import base64
import binascii
import io
import logging
import math

import httpx
from PIL import Image as PILImage

from app.core.config import Settings, get_settings
from app.services import fallback_segmenter

logger = logging.getLogger(__name__)


class MLServiceError(RuntimeError):
    """Raised when the ML service fails or returns an invalid response."""


class MLResult:
    """Validated output of a prediction (mask bytes + measurements)."""

    def __init__(
        self,
        *,
        mask_png: bytes,
        area: float,
        volume: float,
        confidence: float | None,
        model_name: str,
        model_version: str | None,
        source: str,
    ) -> None:
        self.mask_png = mask_png
        self.area = area
        self.volume = volume
        self.confidence = confidence
        self.model_name = model_name
        self.model_version = model_version
        self.source = source  # "ml-service" or "fallback"


def _decode_mask(payload: dict) -> bytes:
    raw = payload.get("mask_png_base64") or payload.get("mask_base64") or payload.get("mask")
    if not isinstance(raw, str) or not raw.strip():
        raise MLServiceError("ML service response is missing the mask image")
    if raw.startswith("data:"):  # allow data URLs like data:image/png;base64,....
        raw = raw.split(",", 1)[-1]
    try:
        return base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise MLServiceError("ML service mask is not valid base64") from exc


def _normalize_mask(mask_bytes: bytes, target_size: tuple[int, int]) -> bytes:
    """Validate the mask is a PNG and resize it to the original image size if needed."""
    try:
        with PILImage.open(io.BytesIO(mask_bytes)) as img:
            if img.format != "PNG":
                raise MLServiceError("ML service mask must be a PNG image")
            img.load()
            mask = img.convert("RGBA")
    except MLServiceError:
        raise
    except Exception as exc:  # Pillow raises several exception types for bad data
        raise MLServiceError("ML service mask is not a valid image") from exc

    if mask.size != target_size:
        mask = mask.resize(target_size, PILImage.Resampling.NEAREST)

    buffer = io.BytesIO()
    mask.save(buffer, format="PNG")
    return buffer.getvalue()


def _parse_measurement(payload: dict, key: str) -> float:
    value = payload.get(key)
    if value is None:
        raise MLServiceError(f"ML service response is missing '{key}'")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise MLServiceError(f"ML service returned a non-numeric '{key}'") from exc
    if not math.isfinite(number) or number < 0:
        raise MLServiceError(f"ML service returned an invalid '{key}' value")
    return number


def _parse_confidence(payload: dict) -> float | None:
    value = payload.get("confidence")
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise MLServiceError("ML service returned a non-numeric 'confidence'") from exc
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise MLServiceError("ML service returned a 'confidence' outside the 0..1 range")
    return number


def _call_ml_service(
    settings: Settings,
    image_bytes: bytes,
    filename: str,
    content_type: str,
    target_size: tuple[int, int],
) -> MLResult:
    url = settings.ml_service_url.rstrip("/") + "/predict"
    headers = {"X-API-Key": settings.ml_api_key} if settings.ml_api_key else {}

    try:
        with httpx.Client(timeout=settings.ml_timeout_seconds) as client:
            response = client.post(
                url,
                files={"file": (filename, image_bytes, content_type)},
                headers=headers,
            )
    except httpx.TimeoutException as exc:
        raise MLServiceError(f"ML service timed out after {settings.ml_timeout_seconds:g}s") from exc
    except httpx.HTTPError as exc:
        raise MLServiceError(f"ML service is unreachable ({exc.__class__.__name__})") from exc

    if response.status_code >= 400:
        raise MLServiceError(f"ML service returned HTTP {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise MLServiceError("ML service returned a non-JSON response") from exc
    if not isinstance(payload, dict):
        raise MLServiceError("ML service returned an unexpected JSON payload")

    mask_png = _normalize_mask(_decode_mask(payload), target_size)
    area = _parse_measurement(payload, "area")
    volume = _parse_measurement(payload, "volume")
    confidence = _parse_confidence(payload)

    model_name = str(payload.get("model_name") or "ml-service")
    raw_version = payload.get("model_version")
    model_version = str(raw_version) if raw_version is not None else None

    return MLResult(
        mask_png=mask_png,
        area=area,
        volume=volume,
        confidence=confidence,
        model_name=model_name,
        model_version=model_version,
        source="ml-service",
    )


def get_prediction(
    *,
    image_bytes: bytes,
    filename: str,
    content_type: str,
    width: int,
    height: int,
) -> MLResult:
    """Ask the ML service for a prediction, falling back to a local segmenter if allowed."""
    settings = get_settings()
    try:
        if not settings.ml_service_url.strip():
            raise MLServiceError("ML_SERVICE_URL is not configured")
        return _call_ml_service(settings, image_bytes, filename, content_type, (width, height))
    except MLServiceError as exc:
        if not settings.ml_fallback_enabled:
            raise
        logger.warning("ML service unavailable (%s); using built-in fallback segmenter", exc)

    result = fallback_segmenter.segment(
        image_bytes,
        pixel_size_mm=settings.ml_fallback_pixel_size_mm,
        slice_thickness_mm=settings.ml_fallback_slice_thickness_mm,
    )
    return MLResult(
        mask_png=result.mask_png,
        area=result.area,
        volume=result.volume,
        confidence=result.confidence,
        model_name=result.model_name,
        model_version=result.model_version,
        source="fallback",
    )