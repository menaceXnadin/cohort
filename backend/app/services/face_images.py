"""Reading pictures sent by browsers. Apart from ``insightface_service`` because importing that
module loads the face models."""
from __future__ import annotations

import base64
import binascii
import io
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.core.face_constants import MAX_DECODE_DIMENSION, MAX_DECODE_PIXELS, MAX_FRAME_BASE64_CHARS

ERROR_INVALID_IMAGE = "invalid_image"


class FrameError(ValueError):
    """A frame that can't be used; ``code`` is the per-frame ``error`` value."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


def _strip_data_url(data: str) -> str:
    return data.split(",", 1)[1] if "," in data else data


def decode_frame(data: Any) -> np.ndarray:
    """Base64 (optionally a ``data:`` URL) -> BGR ``uint8`` image, downscaled to
    ``MAX_DECODE_DIMENSION``. Raises :class:`FrameError` (``invalid_image``)."""
    if not isinstance(data, str) or not data:
        raise FrameError(ERROR_INVALID_IMAGE, "frame is not a non-empty string")
    if len(data) > MAX_FRAME_BASE64_CHARS:
        raise FrameError(ERROR_INVALID_IMAGE, "frame is too large")
    payload = "".join(_strip_data_url(data.strip()).split())
    try:
        raw = base64.b64decode(payload + "=" * (-len(payload) % 4), validate=False)
    except (binascii.Error, ValueError) as exc:
        raise FrameError(ERROR_INVALID_IMAGE, f"bad base64: {exc}") from None
    if not raw:
        raise FrameError(ERROR_INVALID_IMAGE, "empty image")
    try:
        with Image.open(io.BytesIO(raw)) as pil:
            w, h = pil.size
            if w <= 0 or h <= 0 or w * h > MAX_DECODE_PIXELS:
                raise FrameError(ERROR_INVALID_IMAGE, f"unsupported image size {w}x{h}")
            if max(w, h) > 2 * MAX_DECODE_DIMENSION:
                # JPEG only: decode at a reduced DCT scale (much faster), still >= the target.
                pil.draft("RGB", (MAX_DECODE_DIMENSION, MAX_DECODE_DIMENSION))
            pil.load()
            pil = ImageOps.exif_transpose(pil)
            rgb = np.asarray(pil.convert("RGB"))
    except FrameError:
        raise
    except Exception as exc:  # PIL raises many types for corrupt / unknown data
        raise FrameError(ERROR_INVALID_IMAGE, f"undecodable image: {exc}") from None
    return downscale(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))


def downscale(image: np.ndarray, max_side: int = MAX_DECODE_DIMENSION) -> np.ndarray:
    """Shrink so the longest side is at most ``max_side`` (never enlarges)."""
    h, w = image.shape[:2]
    if max(h, w) <= max_side:
        return image
    s = max_side / float(max(h, w))
    return cv2.resize(image, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
