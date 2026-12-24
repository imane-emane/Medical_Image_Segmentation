"""Business workflow for running a prediction and persisting its metrics."""

import logging
import time

from sqlalchemy.orm import Session as DBSession

from app.db.models import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PENDING,
    Image,
    Metric,
    Prediction,
)
from app.services import ml_client, storage

logger = logging.getLogger(__name__)


class PredictionFailedError(RuntimeError):
    """Raised when a prediction could not be completed; the failed row is kept."""

    def __init__(self, prediction_id: int, message: str) -> None:
        super().__init__(message)
        self.prediction_id = prediction_id


def _build_metrics(prediction: Prediction) -> list[tuple[str, float, str | None]]:
    """Measurements stored in the generic `metrics` table for every prediction."""
    metrics: list[tuple[str, float, str | None]] = []
    if prediction.area is not None:
        metrics.append(("area", prediction.area, "mm²"))
    if prediction.volume is not None:
        metrics.append(("volume", prediction.volume, "mm³"))
    if prediction.confidence is not None:
        metrics.append(("confidence", prediction.confidence, None))
    if prediction.processing_ms is not None:
        metrics.append(("processing_time", prediction.processing_ms, "ms"))
    return metrics


def run_prediction(db: DBSession, principal, image: Image, notes: str | None = None) -> Prediction:
    """Create a pending prediction, call the ML service, store the mask and metrics.

    The prediction row is committed before the (slow) ML call so that the
    attempt is recorded even if the service hangs or crashes.
    """
    prediction = Prediction(
        image_id=image.id,
        user_id=principal.user.id,
        session_id=principal.session.id,
        status=STATUS_PENDING,
        notes=notes,
    )
    db.add(prediction)
    db.commit()
    db.refresh(prediction)

    started = time.perf_counter()
    try:
        image_bytes = storage.read_upload(image.stored_filename)
        result = ml_client.get_prediction(
            image_bytes=image_bytes,
            filename=image.original_filename,
            content_type=image.content_type,
            width=image.width,
            height=image.height,
        )
        mask_filename = storage.save_mask(result.mask_png)
    except Exception as exc:  # any failure must be recorded on the prediction row
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        logger.exception("Prediction %s failed", prediction.id)
        prediction.status = STATUS_FAILED
        prediction.error_message = (str(exc) or exc.__class__.__name__)[:1000]
        prediction.processing_ms = elapsed_ms
        db.commit()
        raise PredictionFailedError(prediction.id, prediction.error_message) from exc

    processing_ms = round((time.perf_counter() - started) * 1000, 2)

    prediction.status = STATUS_COMPLETED
    prediction.mask_filename = mask_filename
    prediction.area = round(result.area, 4)
    prediction.volume = round(result.volume, 4)
    prediction.confidence = round(result.confidence, 4) if result.confidence is not None else None
    prediction.model_name = result.model_name
    prediction.model_version = result.model_version
    prediction.processing_ms = processing_ms
    prediction.error_message = None
    db.flush()

    for name, value, unit in _build_metrics(prediction):
        db.add(Metric(prediction_id=prediction.id, name=name, value=float(value), unit=unit))

    db.commit()
    db.refresh(prediction)
    return prediction


def collect_image_files(db: DBSession, image: Image) -> tuple[list[str], list[str]]:
    """Return (upload file names, mask file names) that belong to an image."""
    uploads = [image.stored_filename]
    masks = [p.mask_filename for p in image.predictions if p.mask_filename]
    return uploads, masks


def collect_user_files(db: DBSession, user_id: int) -> tuple[list[str], list[str]]:
    """Return all (upload file names, mask file names) owned by a user."""
    from sqlalchemy import select

    uploads = list(db.scalars(select(Image.stored_filename).where(Image.user_id == user_id)).all())
    masks = list(
        db.scalars(
            select(Prediction.mask_filename).where(
                Prediction.user_id == user_id, Prediction.mask_filename.is_not(None)
            )
        ).all()
    )
    return uploads, [m for m in masks if m]


def remove_files(uploads: list[str], masks: list[str]) -> None:
    """Best-effort deletion of files from disk."""
    for name in uploads:
        storage.delete_upload(name)
    for name in masks:
        storage.delete_mask(name)