"""What each file of a release is for, and the size it is made at (CONTRACT.md, "Roles").

The target is what the tool fits every new image to before the owner sees it; the floor is what a new
asset may never be below. A `legacy` asset, made before these records, is recorded at whatever size it
has and marked `below_floor` instead.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Role:
    name: str
    medium: str               # image | video | audio
    ratio: str | None         # the aspect ratio passed to a model that takes one
    target: tuple[int, int] | None
    floor: tuple[int, int] | None


ROLES: dict[str, Role] = {r.name: r for r in [
    Role("cover-1x1-clean", "image", "1:1", (3000, 3000), (3000, 3000)),
    Role("cover-1x1-text", "image", "1:1", (3000, 3000), (3000, 3000)),
    Role("cover-16x9", "image", "16:9", (3840, 2160), (1920, 1080)),
    Role("cover-9x16", "image", "9:16", (2160, 3840), (1080, 1920)),
    Role("cover-9x16-preview", "image", "9:16", (2160, 3840), (1080, 1920)),
    Role("scene-a", "image", "9:16", (1080, 1920), (1080, 1920)),
    Role("scene-b", "image", "9:16", (1080, 1920), (1080, 1920)),
    # A clip is made at its model's defaults; the video template scales it into the composition, and
    # only the rendered video is checked against its destination.
    Role("clip-scene-a", "video", "9:16", None, None),
    Role("clip-scene-b", "video", "9:16", None, None),
    Role("audio-final-1", "audio", None, None, None),
    Role("audio-final-2", "audio", None, None, None),
    Role("video-16x9", "video", None, None, (1920, 1080)),
    Role("video-9x16-short", "video", None, None, (1080, 1920)),
    Role("video-9x16-preview", "video", None, None, (1080, 1920)),
    Role("video-loop", "video", None, None, None),
    # A story short: a scene clip composited with the song's slice (media-commands overlay-promo-frame),
    # in the clip's own frame rate; it is checked, not recorded.
    Role("short-9x16-story", "video", None, None, (1080, 1920)),
    Role("thumb-16x9", "image", None, (1920, 1080), (1280, 720)),
    Role("thumb-9x16-short", "image", None, None, None),
    Role("thumb-9x16-preview", "image", None, None, None),
]}

# What a step asks to generate, and the asset role the result is recorded under.
GENERATED = {"cover-1x1": "cover-1x1-clean", "cover-16x9": "cover-16x9", "cover-9x16": "cover-9x16",
             "cover-9x16-preview": "cover-9x16-preview", "scene-a": "scene-a", "scene-b": "scene-b"}
CLIPS = {"scene-a": "clip-scene-a", "scene-b": "clip-scene-b"}

MIN_SONG_SECONDS = 60.0
RATIO_TOLERANCE = 0.02  # a 1672×941 render is 16:9 within this; a square is not


def role(name: str) -> Role:
    from .common import Refusal
    if name in GENERATED:
        name = GENERATED[name]
    if name not in ROLES:
        raise Refusal("ROLE_UNKNOWN", f"unknown role {name!r}; roles: {', '.join(sorted(ROLES))}")
    return ROLES[name]


def ratio_off(size: tuple[int, int], target: tuple[int, int]) -> float:
    return abs((size[0] / size[1]) / (target[0] / target[1]) - 1)


# A cover file's role from its name, for adopting releases made before the records. The names are the
# recipe's own (Design, Task 3 step 15: `-text-` and `-preview-` tell the two squares and the two
# 9:16 files apart). The most specific prefix wins.
FILE_PREFIXES = [("cover-1x1-text-", "cover-1x1-text"), ("cover-9x16-preview-", "cover-9x16-preview"),
                 ("cover-1x1-", "cover-1x1-clean"), ("cover-16x9-", "cover-16x9"), ("cover-9x16-", "cover-9x16")]


def role_of_filename(filename: str) -> str | None:
    base = filename.rsplit("/", 1)[-1].lower()
    return next((r for prefix, r in FILE_PREFIXES if base.startswith(prefix)), None)
