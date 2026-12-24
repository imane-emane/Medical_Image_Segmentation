"""Validating and storing uploaded images and generated masks on local disk."""

import hashlib
import io
import logging
import uuid
from dataclasses import dataclass

from PIL import Image as PILImage
from PIL import UnidentifiedImageError

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Pillow format name -> (canonical MIME type, file extension)
_FORMAT_INFO = {
    "PNG": ("image/png", ".png"),
    "JPEG": ("image/jpeg", ".jpg"),
}


class ImageValidationError(ValueError):
    """Raised when an uploaded file is not an acceptable image."""


class StorageError(RuntimeError):
    """Raised when a file cannot be read from / written to disk."""


@dataclass(frozen=True)
class ValidatedImage:
    data: bytes
    width: int
    height: int
    content_type: str
    extension: str
    sha256: str


def validate_image(data: bytes, declared_content_type: str | None) -> ValidatedImage:
    """Check size, real format and integrity of raw image bytes.

    The declared MIME type from the browser is not trusted on its own: Pillow
    must recognise the bytes as PNG or JPEG, and the file must fully decode.
    """
    settings = get_settings()

    if not data:
        raise ImageValidationError("The uploaded file is empty.")
    if len(data) > settings.max_upload_bytes:
        raise ImageValidationError(f"File is too large (max {settings.max_upload_mb:g} MB).")

    try:
        # First pass: read header and verify structure.
        with PILImage.open(io.BytesIO(data)) as probe:
            image_format = probe.format
            width, height = probe.size
            probe.verify()
        # Second pass: actually decode pixels to catch truncated files.
        with PILImage.open(io.BytesIO(data)) as check:
            check.load()
    except PILImage.DecompressionBombError as exc:
        raise ImageValidationError("Image dimensions are too large.") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise ImageValidationError("File is not a valid image. Only PNG or JPG images are allowed.") from exc

    if image_format not in _FORMAT_INFO:
        raise ImageValidationError("Only PNG or JPG images are allowed.")
    if width <= 0 or height <= 0:
        raise ImageValidationError("Image has invalid dimensions.")
    if width * height > settings.max_image_pixels:
        raise ImageValidationError("Image dimensions are too large.")

    actual_type, extension = _FORMAT_INFO[image_format]
    allowed_types = settings.allowed_types
    if actual_type not in allowed_types:
        raise ImageValidationError("Only PNG or JPG images are allowed.")

    declared = (declared_content_type or "").split(";")[0].strip().lower()
    if declared and declared != "application/octet-stream" and declared in allowed_types and declared != actual_type:
        raise ImageValidationError("File content does not match its declared content type.")

    return ValidatedImage(
        data=data,
        width=width,
        height=height,
        content_type=actual_type,
        extension=extension,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def save_original(image: ValidatedImage) -> str:
    """Write the original upload to storage/uploads and return its stored file name."""
    settings = get_settings()
    settings.ensure_directories()
    filename = f"{uuid.uuid4().hex}{image.extension}"
    try:
        (settings.upload_dir / filename).write_bytes(image.data)
    except OSError as exc:
        raise StorageError("Could not save the uploaded image.") from exc
    return filename


def read_upload(stored_filename: str) -> bytes:
    """Read an uploaded image from disk."""
    settings = get_settings()
    path = settings.upload_dir / stored_filename
    try:
        return path.read_bytes()
    except OSError as exc:
        raise StorageError("The uploaded image file is missing from storage.") from exc


def save_mask(mask_png: bytes) -> str:
    """Write a predicted mask PNG to storage/masks and return its stored file name."""
    settings = get_settings()
    settings.ensure_directories()
    filename = f"mask_{uuid.uuid4().hex}.png"
    try:
        (settings.mask_dir / filename).write_bytes(mask_png)
    except OSError as exc:
        raise StorageError("Could not save the predicted mask.") from exc
    return filename


def delete_upload(stored_filename: str) -> None:
    """Remove an uploaded file; missing files are ignored."""
    _unlink(get_settings().upload_dir / stored_filename)


def delete_mask(mask_filename: str) -> None:
    """Remove a mask file; missing files are ignored."""
    _unlink(get_settings().mask_dir / mask_filename)


def _unlink(path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:  # pragma: no cover - best effort cleanup
        logger.warning("Could not delete file %s", path)