# Destinations: each minimum and where it comes from

`lib/release_media/destinations.py` holds these values; this page holds their sources. **When a
destination refuses a file that `stage` passed, both change in one commit**; a step never works around
a refusal.

| Destination | Roles staged there | Minimum | Target | Source |
| --- | --- | --- | --- | --- |
| `template-cover-16x9` | `cover-16x9` | 1920×1080, 16:9 ±2 % | 3840×2160 | the `music-visualizer` template renders its videos at 1920×1080 (its README); a cover below the frame is stretched. Target: the owner's (2026-12-09) |
| `template-cover-9x16`, `template-preview-9x16` | `cover-9x16`; `cover-9x16-preview` | 1080×1920, 9:16 ±2 % | 2160×3840 | the same template's 1080×1920 formats |
| `youtube-thumbnail` | `thumb-16x9` | 1280×720, 16:9, JPG or PNG, ≤ 2 MB (2,000,000 bytes) | 1920×1080 | YouTube Help, "Add video thumbnails" (1280×720 recommended, under 2 MB, JPG/GIF/PNG); GIF is not produced here. Target: the template's thumbnail raised to 1920×1080 (owner, 2026-12-09) |
| `youtube-video-16x9`, `youtube-video-9x16` | `video-16x9`; `video-9x16-short`, `video-9x16-preview` | 1920×1080 / 1080×1920, 60 fps | same | the template's renders; a short below them is re-rendered in the video step, never upscaled or re-encoded |
| `youtube-short-9x16` | `short-9x16-story` (checked with `check`, not recorded) | 1080×1920, 9:16 ±2 %, any frame rate | same | the story short's composite (`media-commands overlay-promo-frame`) draws a 1080×1920 frame and keeps its clip's frame rate, so the 60 fps of the template's renders is not asked |
| `distrokid-cover` | `cover-1x1-text` (the cover with the performer's name; never the clean square) | square, ≥ 3000×3000, JPG or PNG, RGB (no CMYK, no alpha, no grayscale), ≤ 10 MB (10,000,000 bytes: the safe reading of "10 MB") | 3000×3000 | a web search on 2026-12-09 (third-party summaries of DistroKid's artwork rules); DistroKid's own help centre refuses automated reads (HTTP 403). Owner's decision O7 |

The role floors (`lib/release_media/roles.py`) are the owner's decisions of 2026-12-09: the square cover
only at 3000×3000; scene images at 1080×1920; a song over 60 seconds. A scene clip has no floor (owner,
2026-12-09): it is made at its model's defaults, the template scales it into its 1080×1920
composition, and the rendered video is what is checked against its destination.

`stage` refuses a role a destination does not take (`STAGE_ROLE`), and a file whose generated
ancestor (`source_asset`, `sources`) was made under another setting text than the one in force.

Every destination's matte, what transparent pixels become when a file is fitted or staged, is white.
