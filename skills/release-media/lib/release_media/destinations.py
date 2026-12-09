"""Where a file goes and what it must be when it gets there (references/destinations.md has each source).

A refusal by a destination updates this table and its reference in one commit; a step never works
around it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .common import Refusal
from .roles import RATIO_TOLERANCE, ratio_off


@dataclass(frozen=True)
class Destination:
    name: str
    medium: str
    minimum: tuple[int, int]
    target: tuple[int, int] | None
    ratio: tuple[int, int] | None = None        # checked within RATIO_TOLERANCE
    square: bool = False
    formats: tuple[str, ...] = ()               # Pillow format names; empty: any
    rgb: bool = False                           # RGB only: no alpha, no CMYK, no grayscale
    max_bytes: int | None = None
    fps: float | None = None
    remedy: str = "offer an upscale"
    matte: str = "white"                        # what transparent pixels become when fitted
    roles: tuple[str, ...] = ()                 # the only roles staged here

DESTINATIONS: dict[str, Destination] = {d.name: d for d in [
    Destination("template-cover-16x9", "image", (1920, 1080), (3840, 2160), ratio=(16, 9), roles=("cover-16x9",)),
    Destination("template-cover-9x16", "image", (1080, 1920), (2160, 3840), ratio=(9, 16), roles=("cover-9x16",)),
    Destination("template-preview-9x16", "image", (1080, 1920), (2160, 3840), ratio=(9, 16),
                roles=("cover-9x16-preview",)),
    Destination("youtube-thumbnail", "image", (1280, 720), (1920, 1080), ratio=(16, 9),
                formats=("JPEG", "PNG"), max_bytes=2_000_000, roles=("thumb-16x9",),
                remedy="offer an upscale; a file over 2 MB is re-encoded by staging"),
    Destination("youtube-video-16x9", "video", (1920, 1080), (1920, 1080), fps=60, roles=("video-16x9",),
                remedy="re-render in the video step; never upscale or re-encode"),
    Destination("youtube-video-9x16", "video", (1080, 1920), (1080, 1920), fps=60,
                roles=("video-9x16-short", "video-9x16-preview"),
                remedy="re-render in the video step; never upscale or re-encode"),
    # A story short keeps its clip's frame rate (the composite does not resample it), so no fps is asked.
    Destination("youtube-short-9x16", "video", (1080, 1920), (1080, 1920), ratio=(9, 16),
                roles=("short-9x16-story",),
                remedy="re-make the composite from a clip at 1080×1920 or more; never upscale or re-encode it"),
    # The cover DistroKid gets carries the performer's name: the text square, never the clean one.
    Destination("distrokid-cover", "image", (3000, 3000), (3000, 3000), square=True,
                formats=("JPEG", "PNG"), rgb=True, max_bytes=10_000_000, roles=("cover-1x1-text",),
                remedy="offer an upscale of the clean square, then overlay again"),
]}


def destination(name: str) -> Destination:
    if name not in DESTINATIONS:
        raise Refusal("DEST_UNKNOWN", f"unknown destination {name!r}; destinations: {', '.join(sorted(DESTINATIONS))}")
    return DESTINATIONS[name]


def failures(dest: Destination, m: dict[str, Any], *, bytes_checked: bool = True) -> list[str]:
    """What keeps a measured file from its destination; empty when it passes."""
    out = []
    w, h = m.get("width"), m.get("height")
    if not w or not h:
        return ["no pixel size could be measured"]
    if dest.square and w != h:
        out.append(f"not square: {w}×{h}")
    if w < dest.minimum[0] or h < dest.minimum[1]:
        out.append(f"{w}×{h} is below {dest.minimum[0]}×{dest.minimum[1]}")
    if dest.ratio and ratio_off((w, h), dest.ratio) > RATIO_TOLERANCE:
        out.append(f"{w}×{h} is not {dest.ratio[0]}:{dest.ratio[1]}")
    if dest.formats and m.get("format") not in dest.formats:
        out.append(f"format {m.get('format')} is not {' or '.join(dest.formats)}")
    if dest.rgb and (m.get("alpha") or m.get("mode") != "RGB"):
        out.append(f"colour mode {m.get('mode')}{' with alpha' if m.get('alpha') else ''} is not RGB")
    if bytes_checked and dest.max_bytes and m.get("bytes", 0) > dest.max_bytes:
        out.append(f"{m.get('bytes')} bytes is over {dest.max_bytes}")
    if dest.fps and m.get("fps") and abs(m["fps"] - dest.fps) > 0.5:
        out.append(f"{m['fps']} fps is not {dest.fps:g}")
    return out
