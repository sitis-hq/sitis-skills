# Where these provider outputs come from

The stand-in `poyo` (`../bin/poyo`) replays them, and the stand-in `curl` serves the "provider's"
files from local paths; no test calls the provider.

| File | Source |
| --- | --- |
| `catalogue/q-<word>.json` | the public catalogue's answer to the tool's own query (`poyo models --service-type generate --q <word> --limit 100`, which reads `GET /v1/catalog/models?service_type=generate&q=<word>&limit=100`), every page joined, items verbatim, fetched anonymously 2026-12-09. `q-.json` is the whole catalogue (232 entries, three pages), which `audit-recipe` reads; `gpt`, `nano`, `veo`, `generate` and `seedream` are the first words of the settings the tests use. The stand-in pages them as the API does (`--cursor`: the base64 of the offset, as observed) and fails on a query that was not recorded |
| `describe-*.json` | `poyo describe <id>` (`GET /v1/catalog/models/<id>`'s `data`), verbatim, 2026-12-09 |
| `task-image-succeeded.json` | the shape of a finished image task as `poyo task wait --format json` printed it in a cover run (2026-11-24); its id, URL and credits are replaced with invented values |
| `task-music-succeeded.json`, `task-video-succeeded.json`, `task-lyrics-succeeded.json` | **not recorded**: the shapes the recipe's design states for a finished music task (two clips, each `audio_id`, `audio_url`, `duration`), a video task (`files[].file_url`) and a lyric alignment (`files[0].timestampe_lyrics`, the provider's spelling); ids invented |

What the tests rest on, as the catalogue said that day: the query `gpt` also finds `gpt-4o-image`,
which "GPT Image latest" must not take; "GPT Image latest" is the 2.6 family (`fixed`, `flare`,
`sunburst`); "veo fast" is `veo3.1-fast` before `veo3.1-fast-official`; "nano banana" is
`nano-banana-3`; "seedream latest" is `seedream-5.5` before `seedream-5.5-layerize`; `generate-music`
takes its version in `mv` with no default; `veo3.1-fast` lists `720p`, `1080p`, `4k` and bills 36
credits at 720p and 1080p; `gpt-image-2.6-flare` bills 10.58 at its defaults plus 2.5 per reference.
