"""ARC FrameDataRaw -> RGB image helpers for vision model prompts."""

from __future__ import annotations

import base64
import io
from typing import Any

import numpy as np
from PIL import Image
from arc_agi.rendering import frame_to_rgb_array


def latest_frame(obs: Any) -> np.ndarray:
    """Return the last frame layer from an observation.

    FrameDataRaw.frame is a list[np.ndarray]; each array is 64x64 int8 palette indices.
    """
    frames = getattr(obs, "frame", None)
    if not frames:
        raise ValueError("Observation has no frame data")
    return frames[-1]


def frame_to_rgb(frame: np.ndarray, *, step: int = 0, scale: int = 4) -> np.ndarray:
    """Convert a palette-index frame to RGB uint8 using the toolkit color map.

    Uses arc_agi.rendering.frame_to_rgb_array(steps, frame, scale=4).
    """
    return frame_to_rgb_array(step, frame, scale=scale)


def rgb_to_png_bytes(rgb: np.ndarray) -> bytes:
    if rgb.dtype != np.uint8:
        rgb = rgb.astype(np.uint8)
    img = Image.fromarray(rgb, mode="RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def obs_to_png_bytes(obs: Any, *, step: int = 0, scale: int = 4) -> bytes:
    return rgb_to_png_bytes(frame_to_rgb(latest_frame(obs), step=step, scale=scale))


def png_to_data_url(png_bytes: bytes) -> str:
    b64 = base64.b64encode(png_bytes).decode("ascii")
    return f"data:image/png;base64,{b64}"
