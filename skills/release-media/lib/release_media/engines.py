"""Fitting an image to its exact target: Real-ESRGAN up when it is short, Lanczos down to the exact size.

One path, the same for every model (CONTRACT.md, "The fit"):

- first the picture is normalised (`normalize`): EXIF orientation applied, CMYK and embedded ICC
  profiles converted to sRGB, alpha composited onto the destination's matte, mode RGB;
- below the target on either side: Real-ESRGAN x4plus ×4, a second pass only when ×4 is not enough,
  then Lanczos down to the exact target;
- at or above it: Lanczos down only. Nothing is stretched up by resampling, except on the owner's
  explicit Resample choice when the engine cannot run (`fit(..., engine_allowed=False)`).

The engine is the step's pinned library `realesrgan-ncnn-py==2.0.0` (ncnn on Vulkan), model index 4
(`realesrgan-x4plus`). It is faithful: it adds no objects, and it is not a generative upscaler.

MEMORY. ×4 of a 2880² render is 11520², 133 MP. The library's `process_pil` holds the output three
times over (its zero buffer, the wrapper's copy, the returned image), so the tool never gives it the
whole picture: it feeds horizontal strips with a margin above and below, crops each ×4 strip to its
rows and pastes it into ONE output canvas, the only full-size buffer. Within a strip, ncnn tiles on
the GPU by its own `tilesize`. The margin (16 input rows) is not the network's whole receptive field,
which is wider; it follows upstream realesrgan-ncnn-vulkan, which pads its own tiles by 10 px. Whether
a seam is visible on real renders is measured on the box (whole ×4 against strip ×4 of one image).

THE DEVICE is chosen by type and name, never by index: `vulkaninfo --summary` lists the devices in the
order ncnn enumerates them, and on the box index 0 is the integrated GPU (x4plus on 720²: 4.25 s on the
RX 6800M, 30.9 s on the integrated one). The discrete GPU is taken, else the integrated one, else the
CPU (`gpuid=-1`): the same model and output, only slower. The device and every timing are recorded.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import io
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .common import EXIT_ENGINE, EXIT_SHORT, Refusal
from .proc import call
from .roles import RATIO_TOLERANCE, ratio_off

ENGINE_LIBRARY = ("realesrgan-ncnn-py", "2.0.0")
PILLOW_LIBRARY = ("pillow", "13.0.0")
MODEL_INDEX = 4            # realesrgan-x4plus; 0–2 are anime-video models, 3 is x4plus-anime
SCALE = 4
MAX_PASSES = 2
STRIP_ROWS = 256           # input rows per strip
STRIP_MARGIN = 16          # input rows of context above and below a strip, cropped away after
NCNN_TILESIZE = 256        # ncnn's own GPU tile, inside a strip
MATTES = {"white": (255, 255, 255), "black": (0, 0, 0)}


@dataclass
class Device:
    gpuid: int
    name: str
    kind: str              # discrete | integrated | software | virtual | other | cpu


@dataclass
class FitReport:
    engine: str
    passes: int
    factor: float
    source: tuple[int, int]
    target: tuple[int, int]
    device: str | None = None
    normalized: list[str] = field(default_factory=list)
    seconds: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"engine": self.engine, "passes": self.passes, "factor": round(self.factor, 4),
                "from": {"w": self.source[0], "h": self.source[1]},
                "to": {"w": self.target[0], "h": self.target[1]},
                **({"device": self.device} if self.device else {}),
                **({"normalized": self.normalized} if self.normalized else {}),
                "seconds": {k: round(v, 3) for k, v in self.seconds.items()}}


def require_library(dist: str, version: str) -> None:
    try:
        found = importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        raise Refusal("LIBRARY_MISSING", f"attach `{dist}=={version}` to this step (it is not importable here)",
                      EXIT_ENGINE if dist == ENGINE_LIBRARY[0] else 2) from None
    if found != version:
        raise Refusal("LIBRARY_VERSION", f"`{dist}` is {found} here; this tool needs {version}: attach "
                      f"`{dist}=={version}` to this step", EXIT_ENGINE if dist == ENGINE_LIBRARY[0] else 2)


# ── normalising ─────────────────────────────────────────────────────────────────────────────────

def srgb_bytes() -> bytes:
    from PIL import ImageCms
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def save_png(img: Any, path: Any) -> None:
    """A fitted picture as the tool stores it: RGB PNG tagged sRGB, which is what its pixels are."""
    img.save(path, "PNG", icc_profile=srgb_bytes())


def normalize(im: Any, matte: str = "white") -> tuple[Any, list[str]]:
    """The picture as displayed, in sRGB, mode RGB, with no alpha; and what was done to get there."""
    from PIL import Image, ImageCms, ImageOps
    notes: list[str] = []
    orientation = im.getexif().get(0x0112, 1) if hasattr(im, "getexif") else 1
    if orientation not in (None, 1):
        im = ImageOps.exif_transpose(im)
        notes.append(f"exif-orientation-{orientation}")
    icc = im.info.get("icc_profile")
    has_alpha = im.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in im.info
    if im.mode == "CMYK":
        notes.append("cmyk")
    if im.mode.startswith("I;16") or im.mode == "I":
        im = im.convert("I").point(lambda v: v / 256).convert("L")
        notes.append("16-bit")
    if has_alpha:
        rgba = im.convert("RGBA")
        base = Image.new("RGB", rgba.size, MATTES[matte])
        base.paste(rgba.convert("RGB"), mask=rgba.getchannel("A"))
        im = base
        notes.append(f"alpha-on-{matte}")
    if icc:
        try:
            src = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            im = ImageCms.profileToProfile(im, src, ImageCms.createProfile("sRGB"), outputMode="RGB")
            notes.append("icc-to-srgb")
        except (ImageCms.PyCMSError, OSError, ValueError):
            notes.append("icc-unreadable")
    if im.mode != "RGB":
        if im.mode not in ("L", "RGB"):
            notes.append(f"mode-{im.mode}")
        im = im.convert("RGB")
    return im, notes


# ── the device and the engine ───────────────────────────────────────────────────────────────────

def parse_vulkaninfo(text: str) -> list[Device]:
    devices: list[Device] = []
    parts = re.split(r"(?m)^GPU(\d+):\s*$", text)
    for i in range(1, len(parts) - 1, 2):
        index, body = int(parts[i]), parts[i + 1]
        kind_m = re.search(r"deviceType\s*=\s*PHYSICAL_DEVICE_TYPE_(\w+)", body)
        name_m = re.search(r"deviceName\s*=\s*(.+)", body)
        kind = {"DISCRETE_GPU": "discrete", "INTEGRATED_GPU": "integrated", "CPU": "software",
                "VIRTUAL_GPU": "virtual"}.get(kind_m.group(1) if kind_m else "", "other")
        devices.append(Device(index, name_m.group(1).strip() if name_m else f"GPU{index}", kind))
    return devices


def pick_device() -> Device:
    res = call(["vulkaninfo", "--summary"], timeout=60) if shutil.which("vulkaninfo") else None
    devices = parse_vulkaninfo(res.stdout) if res and res.code == 0 else []
    for kind in ("discrete", "integrated"):
        found = [d for d in devices if d.kind == kind]
        if found:
            return found[0]
    return Device(-1, "cpu", "cpu")


Upscale = Callable[[Any], Any]   # a PIL image → that image ×4


@contextlib.contextmanager
def stdout_to_stderr():
    """File descriptor 1 goes to stderr while the engine runs.

    ncnn prints its device line and progress percentages from C straight to descriptor 1 (measured on
    the box); stdout is the tool's one JSON answer, so they are moved where diagnostics go.
    """
    sys.stdout.flush()
    saved = os.dup(1)
    try:
        os.dup2(2, 1)
        yield
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)


def load_engine(device: Device) -> Upscale:
    """The pinned library's Real-ESRGAN on the chosen device; exit 7 when it cannot run here."""
    require_library(*ENGINE_LIBRARY)
    try:
        with stdout_to_stderr():
            from realesrgan_ncnn_py import Realesrgan  # type: ignore[import-not-found]
            engine = Realesrgan(gpuid=device.gpuid, tta_mode=False, tilesize=NCNN_TILESIZE, model=MODEL_INDEX)
    except Exception as e:  # an import or a device failure, reported, never worked around
        raise Refusal("ENGINE_UNAVAILABLE", f"Real-ESRGAN cannot run here ({type(e).__name__}: {e}); "
                      "offer the owner what is possible instead (Resample or Stop)", EXIT_ENGINE) from None

    def run(img: Any) -> Any:
        with stdout_to_stderr():
            return engine.process_pil(img)
    return run


def upscale_x4(img: Any, engine: Upscale) -> Any:
    """×4 of `img`, strip by strip into one canvas (module docstring, MEMORY)."""
    from PIL import Image
    src = img if img.mode == "RGB" else img.convert("RGB")
    w, h = src.size
    out = Image.new("RGB", (w * SCALE, h * SCALE))
    for top in range(0, h, STRIP_ROWS):
        bottom = min(h, top + STRIP_ROWS)
        pad_top, pad_bottom = max(0, top - STRIP_MARGIN), min(h, bottom + STRIP_MARGIN)
        strip = engine(src.crop((0, pad_top, w, pad_bottom)))
        if strip.size != (w * SCALE, (pad_bottom - pad_top) * SCALE):
            raise Refusal("ENGINE_OUTPUT", f"the engine returned {strip.size} for a strip of "
                          f"{w}×{pad_bottom - pad_top}", EXIT_ENGINE)
        y0 = (top - pad_top) * SCALE
        out.paste(strip.crop((0, y0, w * SCALE, y0 + (bottom - top) * SCALE)), (0, top * SCALE))
        del strip
    return out


def fit(img: Any, target: tuple[int, int], engine_factory: Callable[[Device], Upscale] = load_engine,
        device_picker: Callable[[], Device] = pick_device, *, engine_allowed: bool = True,
        matte: str = "white") -> tuple[Any, FitReport]:
    """The image at exactly `target`, normalised (module docstring), and what was done to get there."""
    from PIL import Image
    t0 = time.monotonic()
    img, notes = normalize(img, matte)
    w, h = img.size
    tw, th = target
    if ratio_off((w, h), target) > RATIO_TOLERANCE:
        raise Refusal("ASPECT_MISMATCH", f"{w}×{h} is not the shape of {tw}×{th}; fitting it would stretch "
                      "or crop the picture", EXIT_SHORT)
    report = FitReport("lanczos", 0, max(tw / w, th / h), (w, h), target, normalized=notes)
    current = img
    if (w < tw or h < th) and engine_allowed:
        device = device_picker()
        report.device = f"{device.name} ({device.kind}, gpuid {device.gpuid})"
        engine = engine_factory(device)
        report.engine = "realesrgan-x4plus+lanczos"
        while current.size[0] < tw or current.size[1] < th:
            if report.passes == MAX_PASSES:
                raise Refusal("UPSCALE_SHORT", f"{w}×{h} is still short of {tw}×{th} after "
                              f"{MAX_PASSES} passes of ×{SCALE}", EXIT_SHORT)
            p0 = time.monotonic()
            nxt = upscale_x4(current, engine)
            report.seconds[f"pass{report.passes + 1}"] = time.monotonic() - p0
            current = nxt  # the previous canvas is released here: one full-size buffer at a time
            report.passes += 1
    r0 = time.monotonic()
    if current.size != (tw, th):
        current = current.resize((tw, th), Image.Resampling.LANCZOS)
    report.seconds["resample"] = time.monotonic() - r0
    report.seconds["total"] = time.monotonic() - t0
    return current, report
