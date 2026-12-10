---
name: release-media
description: Generate, fit, offer, approve and hand off a music release's media — audio, covers, scene images and clips, thumbnails, lyric timestamps — through one tool, `scripts/cmr.py`. Use in every Create Music Release step that makes or hands off media. The model is the owner's locked project setting in his own words, never the agent's choice; every file is measured by the tool and checked against where it goes.
---

# Release media

Every media file of a release is made, approved and handed off with `scripts/cmr.py`. The tool
holds the rules a recipe used to state in prose: which model (the owner's setting), what size (fitted
to the target before the owner sees it), who approved (the owner's own button press), and whether a
file meets its destination (measured at hand-off). `CONTRACT.md` is the contract: settings, records,
roles, destinations, exit codes, and what the tool does not enforce.

The provider is the tool's business, not the step's: commands speak of images, clips and songs, and
one adapter module (`lib/release_media/providers/`) talks to the provider. Nothing a step writes
names a provider or a model.

## Rules

1. **Never choose a model.** The model is the project's locked setting (`AI_IMAGE_MODEL_POLICY`,
   `AI_MUSIC_MODEL_POLICY`, `AI_VIDEO_MODEL_POLICY`), written by the owner in his own words ("GPT
   Image latest", "veo fast 1080p"). The tool matches it to the provider's catalogue. When the words
   match several models, or ask for a resolution the model does not list, the tool refuses with the
   candidates (`POLICY_CHOICE`, `POLICY_OPTION_CHOICE`): post them with `offer --policy KIND`, `await`
   the press, then `policy --kind KIND --offer ID`. The choice is kept for the release. When nothing
   matches (`POLICY_UNRESOLVED`), or the setting is unset or not locked, tell the owner and stop. The
   tool reads the stored setting through the platform; the environment changes nothing.
2. **Never call the provider yourself.** Generation goes through `generate-image`, `generate-video`
   and `generate-music`; a song's lyric timestamps through `lyrics-timestamps`. A file the tool did
   not make is not approved and not handed off.
3. **Never ask for a size or a resolution of your own.** The tool sends the prompt, the references,
   the aspect ratio and what the owner's setting names; otherwise the model renders at its defaults.
   The tool fits every image to its role's exact target. A clip is not fitted: the video template
   scales it, and the rendered video is what is checked.
4. **An approval is the owner's button press.** Post choices with `offer`, read them with `await`; the
   tool verifies the reply again before it approves, upscales, resamples or regenerates. An approved
   image, clip or song is made again only with the owner's Redo press (`--offer`), and one press makes
   one new file (a song: its two variants), spent only once the provider took the request. Keep one offer open at a time: a reply is read as the answer to the newest question. A
   scheduled run asks nothing: `offer` refuses, and the step notifies the owner once and stops.
5. **Hand off only with `stage`.** It measures the file against the destination and writes the upload
   copy only when it passes. A refusal (exit 5) comes with the remedy; offer it, never work around it.
6. **A timed-out generation is resumed, not repeated.** Run the same command again: the tool waits on
   the task it already submitted, until its file is recorded; after that the same command is a new
   generation. A render whose fit was refused (exit 7: the engine cannot run here) stays unfinished on
   purpose: once the engine is attached, the same command fits the render already paid for; any other
   refusal of its fit repeats until the owner decides. A song with a variant too short records
   nothing; the same command then makes it again. `SUBMIT_UNCERTAIN` means a submission may have been paid without a task id: ask the
   owner to check the provider's task history, and only then use `--resubmit`.
   `PROVIDER_CLI_CHANGED` means the provider's CLI answers in a shape the tool does not read: stop and
   tell the owner the version and field it names.
7. **Run it without `-I`**: `python3 <skill>/scripts/cmr.py <command> …`, from the step's working
   directory (it reads `current-task.md` there and runs the step's attached CLIs from `.tools/bin`
   there). `-I` hides the step's attached libraries. Never set `PATH` or `AI_SERVICE_URL` for it.

## What the step attaches

The skill cannot install Python libraries or CLIs; each step that runs the tool attaches them, and the
tool checks each one before it works (exit 2 or 7 names what to attach):

| Attachment | Needed for |
| --- | --- |
| `pillow==13.0.0` | measuring, the fit's downscale, the overlay, staging |
| `realesrgan-ncnn-py==2.0.0` | the upscale (Real-ESRGAN x4plus); steps that fit or upscale images |
| the provider adapter's CLI and its credential (`CONTRACT.md`, "The provider") | generation and lyric timestamps |

## Commands

| Command | Use it to |
| --- | --- |
| `policy --kind image\|music\|video [--offer ID]` | see what the setting resolves to (model, version, option), its prompt limit and, for music, the song fields the model takes; with `--offer`, record the owner's pressed choice |
| `generate-image --role R --prompt-file F [--ref K]… [--offer ID]` | make a candidate; the tool fits it to R's target and records it (`asset:<spec>:<R>:<n>`). `--offer`: the owner's Redo press for R |
| `generate-video --scene scene-a\|scene-b --prompt-file F [--offer ID]` | animate the approved scene image at the model's defaults. `--offer`: the owner's Redo press for that clip |
| `generate-music --input-file F [--offer ID]` | make the two song variants; F describes the song: `title`, `style`, `lyrics`, `instrumental`, `avoid`, `style_strictness`, `adventurousness`. `--offer`: the owner's Redo press for an approved song |
| `lyrics-timestamps --asset <approved song> --out PATH` | the approved song's word-level timestamps, written unchanged for the video tool |
| `offer --subject K… --choices approve,approve-all,regenerate,upscale,resample,keep,stop` | post the owner's choices as buttons in one message and record the offer; several scenes: `approve-all,regenerate` gives one OK for all and a Redo each |
| `offer --policy KIND` | post the model or option choice the setting leaves open, one button each with its price |
| `await --offer ID` | wait for the owner's reply; returns the choice or `null` (offer again) |
| `record approve --asset <candidate> --offer ID [--replace-offer ID]` | approve the candidate the owner pressed; replacing an approved file needs the Redo press that made the candidate |
| `upscale --offer ID` | the owner's Upscale (Real-ESRGAN, then exact downscale) or Resample (the same fit without the engine) |
| `fit --asset K \| --file F (--role R \| --dest D)` | the fit on its own |
| `overlay --asset <approved clean square> --text-env NAME` | the text square, from the clean square only; `--preview` on a candidate draws a transient preview that is recorded nowhere |
| `record rendered --role R --file F --source K…` | record a file the step rendered from approved assets (the video template's outputs); a render below its floor is re-rendered |
| `check --role R \| --dest D <file or key>` | measure against a floor or a destination |
| `stage --dest D --asset K --out PATH` | write the upload copy, only if it passes |
| `measure <file or key>` | pixels as displayed, format, mode, bytes, sha256 (and fps, duration, codec) |
| `get KEY` · `query PREFIX` · `validate KEY` · `schema` | read records, validated on read |
| `exposure [--fresh-for ACT]` | what is out of this release, read from `publish-scan:<spec>`, the release's records and the owner's word on nearby uploads (`owner_says_out`): `out` is true, false or `not verified`; with an act, refuses unless the parts it depends on were read in this run: both for `regenerate`, `upscale` and `upload`, YouTube for `story-shorts`, the distributor for `submit`. An upload and the story Shorts need the channel read in this run even when the distributor already says the release is out, and a submit the distributor even when a video is public. With `--fresh-for upload` it answers `upload`: `full-out` only when this release's full video is public or scheduled (a listing or Shorts alone leave it to upload); with `--fresh-for submit`, `submit`: `listed` (any state), `ask` (absent while the song is out on the channel: the owner's question) or `submit` |
| `scan begin [--wait S]` · `scan end [--failed REASON]` | claim the scan of this release (one scanner at a time: another step's live claim is waited on; a claim whose run ended is taken over: an earlier run of this step, a step with no active run, or a claim not renewed for 30 minutes, and so is a next generation claimed but never written (its claim is failed when its record write fails); a second scanner reads the first's result, with `parts_missing`, what this step must still read in the next generation, and `awaiting_answers`, the parts waiting for the owner, with their question) and commit it, or fail it with the reason the step stops. A read the tool refuses ends the claim itself (`"scan": "failed"`) |
| `scan youtube --profile-template-id ID --channels-file F --uploads-file F --records-py P [--answers OID] [--dry-run]` | the channel's part, from youtube-data's `channels --mine` and `uploads --mine --max 5000 --with-stats` (`--mine`, so the owner's search completes a short playlist; no `--since`; it must say `truncated: false`, list each video once and hold at least the channel's stated `videos` as public rows, or it is `UPLOADS_TRUNCATED`; a video the recipe's records name and the list lacks is `UPLOADS_RECORDED_MISSING`: list it again with the `--require-ids` the error gives; one YouTube no longer has on the channel is a question about the release its record names only, `video-gone`, and that release stays not verified until answered). The tool runs youtube-records' `match-uploads` itself (`--records-py`: that skill's `scripts/records.py`) under the release's bound title, the song's own length and every record that owns a video (this recipe's, of its claims only `claim:upload:`, and the Mix recipe's, read whole: `RECORDS_CUT`, `MIX_READ_MISSING`); returns `publish_writes` (youtube-records argv to run) and asks the owner about every upload no press answered yet and no open question lists (when something new is asked, the question lists every upload still open): the presses on every earlier question of the release count, so a later scan, a run its dependency started included, never asks again; a scanner whose claim was taken over asks nothing (`SCAN_NOT_CLAIMED`) |
| `scan distrokid --list-file F… [--release-file F] [--answers OID] [--dry-run]` | the distributor's part, matched under the release's bound title (in Task 1 the instance's name, which it sets to the approved song; in every later step Task 1's Title row, which the instance's name and the record's title must equal, or the owner's press says which: `TITLE_UNCONFIRMED`; with no Title row and no other recorded title, the instance's name as a candidate, bound only when the song is found under it, otherwise asked and never "absent" (a platform-looking name is asked at once); nothing typed is a title); from captures made with `references/distrokid-capture.js`; `next: release-page` names the page to capture; returns `release_write` (youtube-records argv to run). A lone clean entry of the song is its listing on any list, its release page confirming it; signed out, a refused page, or "absent" or a question on a list not proven whole (its button not reading "Show fewer releases", a control that loads more) is `DISTROKID_NOT_VERIFIED`, never "not listed"; only a signed-out page asks for a sign-in. A listing on a list not proven whole sets no date (`ensure-release` keeps the record's, or refuses `DISTROKID_LIST_PARTIAL` without one) |
| `ensure-release` | the first line of "Ensure the release": `propose`, `keep`, or the `write` / `update` argv that takes the distributor's date; refuses while the distributor is unread, read before this run, or read under another title |
| `distrokid-page --kind list\|release --file F… --artist A` · `match-distrokid --list-file F… --title T --artist A` | read-only: what the parser and the matcher make of captured pages (the dry scan) |
| `adopt [--dry-run]` | adoption on demand: every command that reads a cover adopts this release's old covers on first need; `--dry-run` reports what it would adopt and ask |
| `offer --legacy-covers` | only in "Create cover images": one message per release with Upscale, Regenerate or Keep for each old cover that needs the owner's choice, priced |
| `await --offer ID --per-subject` | several presses on one offer, the first per cover wins; a Regenerate fills the covers below it |
| `legacy-covers status\|apply` | the remembered answers the chat still holds; `apply` carries them out after both platforms were read again |
| `story-plan --profile-template-id ID [--slots A,B] [--answers OID]` | the two story Short slots: the first story days on or after the later of D and the moment the full video went or goes public, + 7 days, always ahead; nothing while the full video is neither public nor scheduled (`MAIN_VIDEO_MISSING`), read from the channel in this run. A run a person started puts them to him as buttons, confirmed only by his press (`--answers`); a run its dependency started takes the rule's slots itself (`action: set`) and tells the owner the dates and that he can move them on YouTube until they go out, in a note with one "Other dates" button (the platform sends no message without buttons); once he presses it, the next run he starts answers `other-dates` with `set_slots`, the slots to move; his own dates (`--slots`) carry them in their question, a later run waits on that question rather than supersede it, and his press answers `action: move` with both, each Short then moved with youtube-metadata's `apply_video.py schedule`. `--slots` puts dates he typed to him as buttons. Once that week has long passed it stops on story Shorts already on the channel and asks about the unclear ones, unmatched Shorts near the release included, and only a person's run plans |
| `publish-plan --profile-template-id ID` | when the full video, the 60 s Short and the 30 s preview go out: before the release time scheduled (the preview D − 2 days 19:00, a premiere); after it, the full and the Short public at once, full first, and the preview right after them as an ordinary Short whose description says the song is out now, with the full video's link. `full.short_link`: `placeholder` (scheduled: the `[SHORT_URL]` line is patched before it is public) or `add-after` (public at once: it goes out without the line, which the patch adds) |
| `dry_scan.py` (script) | the read-only dry scan of every release of a project, run by a throwaway step (`rev227`'s dry-scan README); writes only its report |
| `artifacts --asset K… [--file F]… [--summary-file F] --out F` · `verify-artifacts F` | the `update-task` file, each file checked against its record, with `provenance.md` and `provenance.json`; and its check |
| `audit-memory` · `audit-recipe FILE…` | read-only: assets made under another setting text; model names, provider names or size flags in the recipe |

**The flow, the same in every step:** `check` → on exit 5, `offer` → `await` → `upscale` (or, in
Redo, `generate-image`, `generate-video` or `generate-music` with `--offer`) → `record approve` → `stage` → upload.
A file with text is re-made from its clean source with `overlay`, never upscaled with its text.

When the engine cannot run (exit 7), offer again with what is possible: `resample` (the same fit with
Lanczos instead of Real-ESRGAN) or `stop`. There is no paid upscale. When a fit is refused after a
paid render, the render is already stored: the refusal names its key.

## Model knowledge

The tool knows no model by name. What a model takes, costs and does is the provider's catalogue,
read at each call. For the provider's own guidance on its models, the step attaches the provider's
skill beside this one (`CONTRACT.md`, "The provider").
