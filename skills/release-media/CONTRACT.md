# release-media: the contract

What `scripts/cmr.py` reads, writes and answers. A later skill in this repository may read this page
and `lib/release_media` by relative path; nothing here is copied elsewhere.

## Output and exit codes

Every command prints one JSON document on stdout: `{"ok": true, …}`, or a refusal
`{"ok": false, "code": "…", "error": "…", …}`, whatever went wrong, a usage error included.
Diagnostics, and the traceback of an unforeseen error, go to stderr.

| Exit | Meaning |
| --- | --- |
| 0 | done |
| 2 | refused: a setting, a choice the owner must make, a guard, an unverified reply, a bad input. The `error` says what to do |
| 3 | an error the tool did not foresee (`INTERNAL_ERROR`); the traceback is on stderr |
| 5 | a measured file is short of its floor or its destination (`remedy` / `offer_hint` say what to offer) |
| 6 | the provider failed, timed out (`PROVIDER_TIMEOUT`: run the command again to resume the same task), may have taken a submission without a task id (`SUBMIT_UNCERTAIN`), the account's credits are short (`CREDITS_LOW`), or the provider's CLI answered in a shape the adapter does not read (`PROVIDER_CLI_CHANGED`: nothing more is sent); never retried with another model |
| 7 | the upscale engine cannot run here (library, version, device) |

## The model settings

The keys `AI_IMAGE_MODEL_POLICY`, `AI_MUSIC_MODEL_POLICY`, `AI_VIDEO_MODEL_POLICY` are project
credentials of kind `config`, created by the owner with "Locked for agents" on. Each value is the
owner's own words: "GPT Image latest", "nano banana", "veo fast 1080p", "generate music V6".

**Resolving.** Before generating, the tool reads the provider's catalogue and matches the words:

- the setting's name words must begin the model's id or title, word by word; version numbers,
  punctuation, hyphens and case do not count (`gpt image` begins `gpt-image-2.6-flare` but not
  `gpt-4o-image`; `nano-banana`, `nano banana` and `Nano Banana.` are the same words). A number in
  the setting must be in the model. A model that requires an input the step never gives, or an
  `edit` model unless the words say edit, is not a candidate;
- "latest", or no version in the words, keeps the newest version — the first number after the
  family's first word (`veo3.1-fast` → 3.1) — among the matches, even when one model's id is exactly
  the words (`nano banana` is `nano-banana-3`, not the older `nano-banana`). A version word (`V6`)
  keeps that version;
- among the newest, the plain model (no words beyond the setting's) is preferred to its variants
  (`veo fast` → `veo3.1-fast`, not `veo3.1-fast-official`); with no plain one, the owner chooses
  (`GPT Image latest` → the 2.6 family's fixed, flare and sunburst);
- a model that takes its own version from a list with no default (a song model's `mv`) is a
  candidate once per version;
- a resolution word (`1080p`, `4k`, `2K`, punctuation around it aside) is set apart, unless the
  whole text is one model's id or title word for word. It is passed through whichever option of the
  model's schema lists that value (`resolution`, `size`, …: no table per model). Without one, the
  model's defaults apply.
- the catalogue is read page by page to its end, never cut at a page.

One candidate: used. Several (`POLICY_CHOICE`): the tool does not pick; `offer --policy KIND` posts one
button per candidate with its price per generation at the model's defaults, or "price not stated"
when the catalogue does not give one. The credit check before a submission prices the request itself:
its references, duration and options. A resolution word the model does not list
(`POLICY_OPTION_CHOICE`): one button per value of the model's resolution options plus "default", each
with its price. `policy --kind KIND --offer ID` records the pressed choice as `policy:<spec>:<kind>`
with the setting text and the offer it was pressed in (`model_offer`, `option_offer`). The record is
memory, which a run can write, so it is used only while it is one of the current text's matches (an
option: one of the model's values), and only after the owner's press in that offer is read again from
the chat and its label is exactly the button for that model and version, or that value (`Use <model>
[<version>] · <price> · <offer>`; only the price may differ); a single match is never replaced by it.
`policy --offer` refuses a press whose label is not the button for the choice its record names
(`OFFER_LABEL`). Otherwise the owner is asked again — also when the
chosen model has left the catalogue. None (`POLICY_UNRESOLVED`):
the five closest catalogue entries are listed and the step stops.

**Checking.** A generated asset records, at render time, the setting text, the model id, the version
and the option it resolved to. Approval and hand-off compare the text recorded on the asset with the
setting text now, exactly; nothing is re-resolved against a later catalogue. An asset made under
other words is not approved or staged; `audit-memory` lists them. The approval message names the
model each candidate was made with.

**Where the text comes from.** The stored setting, read through the platform's run verb
`ai-integration get-project-config --project-id <id> --key <KEY>`, which the worker answers for the run's
own token with a config's value and its lock (never a secret's). The process environment is not read
for it. The platform's binaries run from their fixed paths in the worker's image
(`/usr/local/bin/ai-integration`, `/usr/local/bin/s3`), the provider's CLI from the run directory's
`.tools/bin`, never from PATH; the worker's address is the one the run was started with (the
outermost process above the tool that carries `AI_SERVICE_URL`; none is `RUN_URL_UNKNOWN`). So a
forgotten, inherited or per-command value, or a stand-in earlier on PATH, changes nothing. Unset is `POLICY_NOT_SET`; a setting
not locked for agents is `POLICY_NOT_LOCKED`, since a run could change it itself; a secret under the key
is `POLICY_NOT_CONFIG` (the worker's `WK_CONFIG_READ_SECRET`); a key the run's step does not declare is
`POLICY_NOT_DECLARED` (`WK_CONFIG_READ_NOT_GIVEN`: the platform lets a run read only the keys its step
declares, as they stood when the run started). Any other refusal is passed through as the platform
gave it (`PLATFORM_REFUSED`).

## The provider

Everything about the provider is in one adapter, `lib/release_media/providers/<name>.py`, chosen in
`providers/__init__.py`; the commands and the recipe are provider-neutral. Today it is PoYo
(`providers/poyo.py`): the attached `poyo` CLI with `POYO_API_KEY`, the adapter's credential. It
follows PoYo's own skill (PoyoAPI/poyo-devtools, `skills/poyo-ai-models`):

- the catalogue is the source of truth for ids, schemas and prices, read at each call;
- the schema and the price are read before a submission; the credits are checked first when the price
  is known (`CREDITS_LOW`);
- only fields the step or the owner chose are submitted; no default is injected;
- every call is marked `--request-source skill`;
- a task id is kept in the step's task journal (`<work>/release-media/provider-tasks.json`) the moment
  it exists. The journal holds unfinished work only: a timed-out wait, an error while polling, or a
  finished task whose outputs are not yet recorded is resumed from it, never submitted again. Once its
  outputs are recorded, the same request again is a new generation (a Redo with the same prompt makes
  a new file). A task is taken as failed only when its own answer says `failed`; then it may go again.
  A submission whose outcome is unknown is refused until someone has checked (`--resubmit`). Only the
  CLI's exit code decides that, never its message: exits 3, 4 and 7 (its key, its credits, its rate:
  401/403, 402, 429) are refusals with no task; exit 5 (any other API status, 400 and 502 alike) and 2
  (a failure outside the API) stay uncertain. A finished task whose outputs the tool refuses (a song
  variant too short, an alignment without words) is a known outcome too: nothing of it is recorded and
  the same request may go again. A Redo request is journalled under its press: the press is read again
  on every run, a resume included, and spent once, with the task it made;
- every answer is checked for the fields the adapter reads — a catalogue entry's id, schema,
  properties, allowed values and billing; a task's status and files; the account's credits figure;
  the CLI's version — before it is used. An answer without one is `PROVIDER_CLI_CHANGED`, naming the
  CLI version and the field, and nothing more is sent. Every generated asset records the CLI and its
  version (`provider_cli`);
- the catalogue's cursor is, as observed, the base64 of the offset, and the CLI prints a page's items
  without it; the adapter asks the next page by the number of entries read, ends only on an empty
  page (a short one may be the API's cap), and refuses a page that repeats the last.

A song is described in neutral fields (`title`, `style`, `lyrics`, `instrumental`, `avoid`,
`style_strictness`, `adventurousness`); the adapter maps them to the model's own, and `policy --kind
music` lists the ones the resolved model takes. Lyrics without `instrumental` are sung (`instrumental`
false); a model run in its custom mode needs a `title`, refused before anything is paid for. Lyric timestamps come from the adapter too
(`lyrics-timestamps`), kept in the provider's shape, which the video tool reads.

## What is not enforced

The tool's records live in template memory, which a run can also write (`ai-integration
upsert-template-record`), and `current-task.md` and the task journal are files in the run's own
directory. In v1 records are not authenticated. So "only a file the tool produced is approved" and
"the owner pressed this" are conventions the tool keeps, not guarantees against an agent that forges
a record:

- a forged offer whose `offered_at` sits just before a real press, or a forged asset carrying the
  digest of a file the agent made, passes the checks;
- editing "Started by" in `current-task.md` defeats the scheduled-run refusal;
- the setting's text is the stored, locked config, read by the run's own binary from the run's own
  worker. That stops an accidental value, not a hostile agent: one that writes its own launcher (the
  tool's binary table is Python it can rewrite) or fakes the platform's answers, or that uses the
  database's service-role key agents still hold (the platform's named debt, board issue #176) to write
  a stored value directly. The lock stops the platform's own writes and the agent's verbs, not that;
- `ffprobe` and `vulkaninfo` are the system's, found on PATH;
- a remembered choice is checked against the current matches and the owner's press, but the offer it
  names is itself memory: a forged offer whose label equals a real press passes, as above.

What does hold: a button press is read again from the chat, where a run cannot post as a person; a
measurement is the tool's own; a hand-off is measured when it is written. Records are to be signed
once a key exists that agents cannot read.

## Roles

| Role | Medium | Ratio | Target | Floor (new assets) |
| --- | --- | --- | --- | --- |
| `cover-1x1-clean`, `cover-1x1-text` | image | 1:1 | 3000×3000 | 3000×3000 |
| `cover-16x9` | image | 16:9 | 3840×2160 | 1920×1080 |
| `cover-9x16`, `cover-9x16-preview` | image | 9:16 | 2160×3840 | 1080×1920 |
| `scene-a`, `scene-b` | image | 9:16 | 1080×1920 | 1080×1920 |
| `clip-scene-a`, `clip-scene-b` | video | 9:16 | — | — (the template scales it; the render is checked) |
| `audio-final-1`, `audio-final-2` | audio | — | — | over 60 s |
| `video-16x9`, `video-9x16-short`, `video-9x16-preview`, `video-loop` | video | — | — | per destination |
| `short-9x16-story` | video | 9:16 | — | 1080×1920; checked with `check --dest youtube-short-9x16`, not recorded |
| `thumb-16x9` | image | — | 1920×1080 | 1280×720 |
| `thumb-9x16-short`, `thumb-9x16-preview` | image | — | — | — |

A `legacy` asset (adopted, made before the records) is recorded at its size with `below_floor` set;
`stage` refuses it until it is upscaled.

## The fit

Every generated image is fitted to its role's target before the owner sees it, and the same fit serves
`fit` and `upscale`:

- first it is normalised: EXIF orientation applied, CMYK and an embedded ICC profile converted to sRGB,
  alpha composited onto the destination's matte (white unless the destination says black), 16-bit
  and palette images brought to RGB. The record's `method.normalized` names each step taken;
- below the target on either side: Real-ESRGAN x4plus ×4 (`realesrgan-ncnn-py==2.0.0`, model index 4),
  a second pass only when ×4 is not enough, then Lanczos down to the exact target;
- at or above it: Lanczos down only. Nothing is stretched up by resampling, except on the owner's
  Resample press (`upscale --offer` with a `resample` choice): the same fit with Lanczos instead of
  the engine;
- a shape more than 2 % off the target's is refused, never stretched or cropped;
- the file is saved RGB and tagged sRGB. A JPEG written by `stage` is 4:4:4, tagged sRGB.

The engine is fed horizontal strips with a margin, pasted into one output canvas, so no more than one
full-size buffer is held; within a strip ncnn tiles by its own tile size. The margin (16 input rows)
is narrower than the network's receptive field; whether a seam shows on real renders is measured on
the box. The device is the discrete GPU named by `vulkaninfo --summary`, else the integrated one, else
the CPU (the same model and output). The record's `method` holds the engine, passes, factor, sizes,
device and the seconds of each pass, the resample and the whole.

When a fit is refused after a paid render, the render and its prompt are already stored; the refusal
carries `render_s3_key` and `provider_task_id`.

## Records (`v = 1`)

Written only by the tool, through `ai-integration upsert-template-record` with a condition
(`--if-absent`, or `--if-updated-at` of the read). Validated on read: a record that fails is listed
with its reason and never used.

```
asset:<spec>:<role>:<n>   a candidate        asset:<spec>:<role>   the approved one
  role, origin (generated | upscaled | resampled | overlaid | rendered | legacy), state (candidate | approved)
  model, version?, option?, policy {key, text, model, version?, option?}, provider_task_id   iff generated
  regenerate_offer                                  a candidate made by the owner's Redo press
  source_asset, method {engine, passes, factor, from, to, device, seconds, offer?}   iff upscaled | resampled
  source_asset                                      iff overlaid
  source_asset, sources[]                           iff rendered (approval {derived_from: sources})
  s3_key, width, height, bytes, sha256, format, mode   measured by the tool (+ fps, duration_s, codec, sample_rate)
  render {s3_key, width, height, …}, prompt_s3_key, refs   generated images: the render before the fit
  below_floor, legacy_note                          legacy only
  approved_at, approval {message_id, label} | {derived_from} | {legacy}   approved only
  libraries {pillow, realesrgan-ncnn-py}

progress:<spec>:covers    stage (concept | select-1x1 | 16x9 | 9x16 | preview | finalize | done), approved {role → key}, …
offer:<spec>:<id>         id, subject (an asset key, or policy:<kind>), subjects?, dest?, text? (the setting text asked about),
                          choices [{label, action, asset?, assets?, factor?, engine?, model?, version?, field?, value?}],
                          offered_at, answer {message_id, author_id, text, at}?, choice?,
                          used_at? (a Redo press made its file), replaced_at? (its file replaced the approved one)
policy:<spec>:<kind>      medium, text, model?, version_field?, version?, option? {field, value}, offer, chosen_at
handoff:<spec>:<dest>     dest, asset, measured, minimum, result (ok | upscaled | re-rendered | refused), at, out
```

`covers:` and `cover:` keys are not part of this contract and are never read.

## Destinations

`references/destinations.md` holds each destination's minimum, target and source.
