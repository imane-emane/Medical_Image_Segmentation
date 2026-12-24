"""Built-in fallback segmenter (Otsu threshold) used only when the ML service is down.

The real predictions come from the machine learning service. This small,
deterministic algorithm keeps the application usable during demos and tests
when that service is not running; predictions created this way are clearly
labelled with model_name="fallback-otsu-threshold".
"""

import io
from dataclasses import dataclass

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class FallbackResult:
    mask_png: bytes
    area: float
    volume: float
    confidence: float | None
    model_name: str
    model_version: str


def _otsu_threshold(gray: np.ndarray) -> int:
    """Find the intensity threshold that maximises between-class variance."""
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


def segment(image_bytes: bytes, pixel_size_mm: float, slice_thickness_mm: float) -> FallbackResult:
    """Segment bright regions from the grayscale image and compute area/volume."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        gray = np.asarray(img.convert("L"), dtype=np.uint8)

    threshold = _otsu_threshold(gray)
    mask = gray > threshold

    height, width = mask.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[mask] = (255, 38, 38, 230)  # translucent red overlay

    buffer = io.BytesIO()
    Image.fromarray(rgba).save(buffer, format="PNG")

    area_mm2 = float(mask.sum()) * pixel_size_mm * pixel_size_mm
    volume_mm3 = area_mm2 * slice_thickness_mm

    return FallbackResult(
        mask_png=buffer.getvalue(),
        area=round(area_mm2, 4),
        volume=round(volume_mm3, 4),
        confidence=None,
        model_name="fallback-otsu-threshold",
        model_version="1.0",
    )