"""Measuring a file: what is recorded and checked is always the tool's own measurement, never a claim.

Images with Pillow (the step pins it), media with ffprobe (in the worker image). Measuring is not a
judgement of quality; it is pixels, format, mode, bytes and a digest.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .common import Refusal
from .proc import call

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".tif", ".tiff", ".bmp"}


def sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def image(path: str | Path) -> dict[str, Any]:
    from PIL import Image
    try:
        with Image.open(path) as im:
            alpha = im.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in im.info
            orientation = im.getexif().get(0x0112, 1) or 1
            # The size as displayed: orientations 5–8 turn the stored picture a quarter.
            w, h = (im.height, im.width) if orientation in (5, 6, 7, 8) else (im.width, im.height)
            out = {"width": w, "height": h, "format": im.format, "mode": im.mode, "alpha": bool(alpha),
                   **({"orientation": orientation} if orientation != 1 else {})}
    except OSError as e:
        raise Refusal("MEASURE_FAILED", f"{path} is not an image Pillow can read: {e}") from None
    p = Path(path)
    return {**out, "bytes": p.stat().st_size, "sha256": sha256(p)}


def media(path: str | Path) -> dict[str, Any]:
    res = call(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
               timeout=120)
    doc = res.json()
    if res.code != 0 or not isinstance(doc, dict):
        raise Refusal("MEASURE_FAILED", f"ffprobe could not read {path}: {res.stderr.strip()[:300]}")
    streams = doc.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    out: dict[str, Any] = {"format": (doc.get("format") or {}).get("format_name")}
    dur = (doc.get("format") or {}).get("duration")
    if dur is not None:
        out["duration_s"] = round(float(dur), 3)
    if video:
        out.update(width=video.get("width"), height=video.get("height"), codec=video.get("codec_name"))
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
        num, _, den = rate.partition("/")
        out["fps"] = round(float(num) / float(den or 1), 3) if float(den or 1) else None
    if audio:
        out["audio_codec" if video else "codec"] = audio.get("codec_name")
        out["sample_rate"] = int(audio.get("sample_rate") or 0) or None
    p = Path(path)
    return {**out, "bytes": p.stat().st_size, "sha256": sha256(p)}


def any_file(path: str | Path) -> dict[str, Any]:
    return image(path) if Path(path).suffix.lower() in IMAGE_SUFFIXES else media(path)


def as_json(m: dict[str, Any]) -> str:
    return json.dumps(m, sort_keys=True)
