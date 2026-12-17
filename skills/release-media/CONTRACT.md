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

No asset is recorded below its floor, adopted ones included (this replaces `below_floor`, which let a
short file be recorded and refused it at `stage`): an old file that misses its floor or its shape is
offered to the owner instead.

## Covers made before the records

A release whose cover step ran before the records has files and no records. The first command that
reads a cover adopts them (`progress:<spec>:covers.legacy_report` holds one entry per old file:
`adopted`, `failed`, `unresolved` or `awaiting-owner`, with the reason). The file's role is read from
its name (`lib/release_media/covers.py`); two files for one role, or a name no role owns, is
`unresolved`.

- Nothing is adopted or offered while `exposure` is `not verified` (`EXPOSURE_NOT_VERIFIED`).
- An out release (public or scheduled on YouTube, or listed on the distributor) adopts what passes and
  reports the rest; no change is offered (`RELEASE_OUT`; a scheduled video is removed on YouTube by hand
  first).
- Otherwise a file that passes and was made by the model today's image setting resolves to is adopted
  silently. A file below its floor offers Upscale or Regenerate; a file of the wrong shape, or one whose
  upscale failed, offers Regenerate only; a file made by another model offers Regenerate or Keep. The
  model is read from the old run's own `covers:<spec>` record when it has one, else it is `unknown`.
- A release that goes out while covers await the owner gets no choice either: the next command that
  reads a cover adopts what passes and reports the rest.
- When the YouTube part keeps `nearby_unmatched` uploads, the offer lists them with "None of the listed
  videos is <title>" and "One of the listed videos is <title>"; nothing is carried out until the first
  is pressed (`NEARBY_UNCHECKED`), and the second makes the release out (`RELEASE_OUT`).
- Only "Create cover images" asks (`offer --legacy-covers`); every other step refuses a cover that awaits
  the owner (`LEGACY_COVER_AWAITING`, naming that step) or failed (`LEGACY_COVER_FAILED`, exit 5).
- The chain is `cover-1x1-clean` → `cover-16x9` → `cover-9x16` → `cover-9x16-preview`: a Regenerate
  re-makes every cover below it, and the square with text is always re-made from the clean square.
- Each label ends with ` · <offer id>`. The first press per cover wins; typed text is ignored; presses
  after a newer offer superseded the old one are `late`. An answer is remembered in
  `legacy-covers:<spec>` and used only while the chat still holds the press, the old file is unchanged
  and, for a Regenerate not yet carried out, the setting's text is unchanged.

## What is out (`publish-scan:<spec>`)

One record per release, the only place that says whether it is out. An incomplete read, a page the
parser does not recognise or a record that cannot be placed is never "not out" and never `absent`: it
is `not verified`, or a question to the owner.

- **YouTube.** From the channel named by YouTube Onboarding's `profile:channel` (another channel is
  `CHANNEL_MISMATCH`). The uploads list must say it is whole (`truncated: false` from youtube-data's
  `uploads`, with a status row for every item), lists each video once, and holds at least as many
  public rows as the channel's own count (`videos` in `channels --mine`, which counts only its public
  ones); anything else is `UPLOADS_TRUNCATED`. YouTube's uploads playlist skips a video at a page
  boundary however it is paged, so `uploads` completes a short list with the owner's own search
  (`search.list` with `forMine`, each added id confirmed by `videos.list`). Every video this release's
  publication set holds on the platform, and every one the recipe's older records name (`publish:`,
  `youtube:`, `claim:upload:`, kept only for this check: they decide nothing else), must be in the list: one missing is
  `UPLOADS_RECORDED_MISSING`, and the list is read again with `--require-ids <the ids>`, which asks for
  them by id. One of the set's that YouTube then confirms it does not have on this channel (`videos.list`
  answers nothing, or another channel's) is asked about, that release only (`video-gone`: read it from
  the channel as it is now; the queue's item stays until the owner cancels it in Publishing, and puts
  nothing out: the part marks it `gone`): that release stays not verified until the owner answers, and
  every other release is read as usual. An older record's video YouTube no longer has is no question. An id `videos.list` could not answer about fails the uploads read. The tool runs
  youtube-records' `match-uploads` itself: the release's bound title (below), the song's own length (the approved audio's record, or the latest passed audio
  run's file, measured), the publications (`--publications-file`: the step's unfiltered
  `list-publications` answer, this recipe's sets and those of the recipes it reads; ADR-689) and the
  records the matcher still reads, this recipe's (`release:`, `mix:`, `publish:`, `youtube:`,
  `claim:upload:`; of the claims only an upload's, the scans' own claims, which the platform keeps for
  good, would reach the read's limit) and the Mix recipe's whole memory (its id and record count are the
  briefing's "Reads from other processes" line). The platform's read has no paging: 500 rows, its most,
  is `RECORDS_CUT`, and fewer Mix records than the briefing states too. A video an item of this
  release's set (`release:<spec>`) names is the release's, whatever the item's state; one another set
  holds is that set's (`excluded`, `owned_by: publication:<set>:<role>`). The publications decide what
  went out (youtube-records' rule 17): a handed-off item is scheduled, a published one has the
  visibility it records, and an imported or scanned one (`on_platform`) and one the queue still holds
  take the channel's reading; of the queue's and the channel's reading, the one further out stands
  (public, then scheduled, then private or unlisted). The part keeps this release's set as
  read (`publications`: id, role, state, out, video, format, title) for `exposure`. A title with words
  beyond the song's makes an upload `ask`; with another release of the same title, every upload no set
  holds is `ask`. The matcher drops the channel's noise words only beside the title (a bracket, a tag, a
  segment after a separator): "Love Story" is `ask` for "Love". The release's subgenre (Task 2's
  Subgenre row, else its `audio:<Spec id>:subgenre` record) is given to it to ignore, so the recipe's
  own titles, `Artist – Song (format) SubGenre`, are the song's. Each upload's format, long or short, is
  the matcher's: measured against the song's length (from 80 % of it, or over 180 s, it is long), never
  YouTube's 180-second Short limit alone, under which a two-minute song's full video falls, and long
  whenever an item of this release's set says so; an item's `short` stands only for an upload of unknown length. In "is it out" an
  item's `long` wins over a scan's reading of the same video.
  **A match only counts as out; nothing is recorded or asked from it.** A held upload, and an unheld one
  the matcher classes `full` or `short`, count by their status (public, scheduled, private), several full
  videos alike. An unheld `ask` one counts the same in an old release, where it may be the song; in a new
  one it is a `lookalike`, reported and not out (a new release's videos are the queue's), and `unknown`
  while its length is unknown. An upload whose status was not read leaves the part unverified.
- **The owner's links.** A release is old when the channel has it public or scheduled (a held upload, or
  a `full` or `short` match), the distributor lists it `live`, or it is committed and its date has
  passed (the day after its date); it is new, and nothing of it is asked, when its set holds a live
  `full-16x9` with texts (an item the queue was given and the owner did not reject or cancel:
  `record-publication` gives an item none). For an old release, in a run a person
  started and at most once per run, the scan asks the owner (`links:youtube`, one Done button) for the
  links of every kind its set holds nothing of: the full video (`full-16x9`), the preview
  (`preview-9x16`), the Short (`short-9x16`), the story Shorts (`story-a`, `story-b`); a kind is held by a
  live item of its roles, numbered ones included, or any item with texts. The question names the
  uploads that look like them (`matched`: `full`/`short` matches; `shown`: `ask` ones) and the links
  refused last time. His answer is his messages after the question up to his Done press, read from the
  chat by `scan links`: nothing is read before Done or after it, so a link he posts later in the step's
  chat is no answer. Each YouTube link is read with youtube-data's `videos --with-files` and recorded
  only when it is on the project's channel, its upload did not fail, no other set the run reaches holds
  it (nor the matcher's `excluded`), and its length and frame fit a role: a Short runs at most 180 s and
  is vertical or square (`story-a`, then `story-b` when its title holds "(story)"; `preview-9x16` up to
  45 s; else `short-9x16`), the full video is landscape or square and runs 80 % to 125 % of the song
  (`full-16x9`). Private, unlisted and scheduled videos are recorded too: a record says what is on the
  platform, and the channel read says where. Each is returned in `publication_records`: the flags of
  `ai-integration record-publication` (`--set-key release:<spec> --label <title> --origin imported
  --outcome verified --destination-id <the project's YouTube destination> --role <role> --format
  <format> [--idea <the release's>] --platform-id <id> --platform-url <its watch URL>`), which the step
  runs exactly as given. Roles are counted at the destination recorded to (the queue keeps one live item
  per destination and role). A role an item already out holds takes its next number (`short-9x16-2`;
  ADR-814); one an item not yet out holds (proposed, approved, acting, unknown) is a conflict
  (`role_conflicts`), never a number, since that item would go out as a second copy: the owner rejects
  or cancels it in Publishing and a later run records the video. The destination is the project's one
  YouTube destination (`list-destinations`), or of several the one the set already uses; without one
  nothing is recorded and the answer names the problem (`destination_problem`: `DESTINATION_MISSING`,
  `DESTINATION_AMBIGUOUS`).
  **What his Done settles.** Once every link of his answer is in the set, each kind he did not link is
  settled and never asked again: "never published", or, when the question named a `full`/`short` match
  of its format, "declined" (that upload keeps the kind out, and is never recorded). An `ask` upload the
  question showed is then not this release's, once every kind of its format is held or settled; an
  upload it did not show (new since) still counts. A link not yet recorded settles nothing (`pending`:
  `scan links` records it first); one no role or destination can take yet (`blocked`: a role an item not
  yet out holds, no YouTube destination) waits for the owner to clear it in Publishing, and nothing more
  is asked meanwhile; a refused one is named in the question a later run a person starts sends. The
  question's record (`kinds`, `matched`, `shown`) is memory, which a run can write, as the scan's question
  records always were: what it settles still needs his Done in the chat. The answer lives in the chat, which a run cannot write; the question is this recipe's `offer:`
  record (`kinds`, `matched`, `shown`, `run`, and `links`: the Done's time and each link's check), which
  says nothing of what went out: the publications do (youtube-records' rule 4). No publications fact
  exists for "this role never went out", and none is invented.
  **Facebook and Instagram.** A post there is a kind of its own once a verb can verify its link: Meta's
  adapter (its posts' inventory and reads, sitis-hq/sitis#603) is not built, and no step holds a Meta
  connection. Until then neither is asked for, and a pasted link is only reported (`meta_links`), never
  recorded.
  Public uploads within 60 days of the release that did not match are
  kept (`nearby_unmatched`) for the owner's check before covers are offered on a release not out.
- **The distributor.** From every page of My Music and the release's own page. My Music states no count
  of releases; it shows five and a "Show all releases" button (`button#show-all-btn`) that reads "Show
  fewer releases" once every release is shown. A list is whole only when, on its last page, that button
  reads "Show fewer releases" (the capture's `toggle_text`) and no control loads more: the owner's rule,
  read on the live page by the dry scan of 2026-12-09 (`distrokid.WORDING`). A release whose own
  album (its `release:` record's, or an older `publish:distrokid:<song>` record's) is not among the rows
  of a whole list (taken down, or a wrong record) is asked about, that release only (`album-gone`: read
  it from the list as it is now); until the owner answers it is not verified, and every other release is
  read as usual. Nothing is pressed but "Show all releases", once, and paging. A list of no rows is not
  proven whole while the page's words for an empty list are unknown. A row's title is the first line of
  its link's text (title, format and artist on lines of their own); the artist is read from that last
  line alone, never from words elsewhere in the row (a title, or a longer name such as "DJ Neon Hearts",
  can hold the name's words), and is the account's when it equals the name with spaces and case ignored
  ("NeonHearts" for "Neon Hearts"). Any other name is another artist, and a line shared with another
  ("&", "x", "with", "and", a comma, a feature) is a credit: both are asked. A match on the row's text alone, not
  its title, is a question; so is an entry another release records, and any entry when another release
  has the same title. Only "absent" needs a whole list: a lone clean entry of the song, confirmed on its
  release page, is its listing on any list; it makes the release out, but no date is taken from it until
  a whole list is read, since another entry of the song may be further down. A sign-in is asked for only when a page is signed out (an
  error or challenge page is no sign-in problem), at most once per 12 hours for the account
  (`session-request:DISTROKID_COM_SESSION`, written before the request, so of two steps asking at once
  one sends it), whichever release asks.
  The state is read from the status block (or short lines by the release date); a listing whose state is
  not shown, or whose status block names several states, is `unknown`, never guessed, still listed, so
  out. Each part records the title it was read under (`title_tokens`); a part read under another title
  than the bound one is no read, a listing or a public video still counting as out.
- **The title.** The title a release is read under is bound to the song. In “Create text content” it is
  the instance's name, which that step sets to the title the owner approved, before anything is read. In
  every later step it is Task 1's latest passed summary's `Title` row, and the instance's name and the
  release record's title must equal it (as words). When Task 1 has no `Title` row and the record has no
  other title, the instance's name is the title as a candidate (Task 1 names the instance after the song
  once its title is known): it binds when the song is found under it (a row on My Music, a video on the
  channel, or the other part read under it found the song); a scan that finds nothing under it asks the
  owner (`TITLE_UNCONFIRMED`) and never reads "absent". A name that looks like the platform's (the
  recipe's name as a run of its words, a date, braces, "(2)", "copy", only generic words), or one whose
  recipe cannot be read (`find-spec-template`), is asked at once. When the titles differ, or the name is
  asked, the owner is asked which title is the song's (buttons, once per set of titles, remembered) and
  nothing is read until he has said (`TITLE_UNCONFIRMED`); a scheduled run asks nothing and stops.
- **Questions.** A question is recorded only once its message was sent, and supersedes the older one of
  its subject then. Passing a superseded question's id is refused (`OFFER_SUPERSEDED`); a press on it
  still counts for the items only it listed. Each distributor entry, and each video of the set gone from
  the channel (`video-gone`), is answered by the newest question that listed it, read from the chat by
  every later scan, with or without `--answers`: an answer is remembered, so a later step, or a run its
  dependency started, never asks again. "None of these" answers every entry its question listed and only
  those: an entry the question did not show is never discarded by it, and a new one is asked in a
  question of its own. An item an open question lists is not asked again, with or
  without `--answers`: the part records that question's offer. When something new must be asked, the
  new question lists every item still open with it, so the question it supersedes leaves none behind.
- **Claims.** One step scans a release at a time (`scan begin` claims `scan:<spec>:<generation>`; the
  record's `claim` names the run, its start and when it was claimed or last written). A claim never
  expires on the platform, so a scan never leaves one behind: `scan end` commits it, `scan end --failed
  <reason>` fails it on any other stop, and a read the tool refuses fails it itself. A claim left by a run
  that ended anyway is taken over: by a retry of the same step (its chat), by any step once the claiming
  step has no active run (both fail the old intent: a scan is a read), and after 30 minutes without a
  write (the platform lets only a live step settle its claim, so that one is left; its writes are
  refused, the record's claim being no longer its, and it sends no question and asks for no sign-in). The
  same rules apply to a next generation claimed but named by no record: its claim is failed when the
  record write after it fails, and one whose step has no active run, or whose step's latest run ended
  after it was claimed, is taken over; one unchanged for 30 minutes is passed over for the following
  generation. Another step's live claim is waited on. A step
  that finds another's scan gets `parts_missing`: the parts it holds that scan lacks, read before this
  run or (the distributor) under another title, which it reads in the next generation; and
  `awaiting_answers`: the parts read in this run that wait for the owner, with their question, which it
  reads with `--answers` rather than ask again.
- **Freshness.** Each act needs the parts it depends on read in the same run (`SCAN_STALE`): regenerating,
  upscaling and uploading need both; story Shorts need YouTube; a submission needs the distributor. An
  upload and the story Shorts need the channel read in this run even when the release is out already, and
  a submission the distributor even when a video is public: only the distributor says whether the song
  is on it. A submission's answer is the distributor's state (`submit`: `listed`, `ask` when the song is
  absent there but out on the channel, or `submit`); an upload's is whether this release's full video is
  public or scheduled (`upload`: `full-out` or `upload`), never `out` as a whole. What went out on
  YouTube is the channel's reading and this release's set as the same scan read it; no `publish:` record
  decides it. An item of the set the queue is acting on, or whose outcome is unknown, means the release
  is never read as not out (`not verified` unless something else is out; `uncertain` names their roles);
  a channel's part read before the scan read the publications is not verified.
  The owner's "one of the listed videos is the song" makes the release out for every act.
  Timestamps are compared as instants, whatever their form. The run's id and start are the platform's
  own lines in `current-task.md` (`Run id`, `Run started at`, UTC with Z; ADR-666). A briefing without them
  comes from an older worker: every command that needs the run refuses `RUN_START_MISSING`.

The release kind is youtube-records'; the publications are the queue's (ADR-689): the scan writes
neither, it returns the exact arguments (youtube-records' for the release, `record-publication`'s for
a video already out), and the step runs them. The distributor's date wins over a held or committed one,
the earlier date going to `moves`; a song live on the distributor is released without any record of a
video. `ensure-release` proposes a date only on a distributor read made in this run
under the release's title. A dropped release the distributor lists is recorded committed, and the note
says so. Nothing changed is `keep`.

## Provenance

`artifacts` writes, beside the step's files, `provenance.md` for the owner and `provenance.json` for a
validator: one row per file with its origin (generated in this run or an earlier one, adopted, upscaled,
resampled, overlaid, rendered locally, or written by the agent), its model, what it was made from, the
engine and factor of a fit, and its sha256. Both are rebuilt from the records, never written by hand;
`verify-artifacts` rebuilds them and compares byte for byte, with "this run" being the run that
checks, never what the file says of itself. Each record a run makes carries
`made_in {chat_id, run_id, run_started_at}`; "this run" is the same `run_id`.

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
  made_in {chat_id, run_id, run_started_at}         the run that made it
  model, version?, option?, policy {key, text, model, version?, option?}, provider_task_id   iff generated
  regenerate_offer                                  a candidate made by the owner's Redo press
  source_asset, method {engine, passes, factor, from, to, device, seconds, offer?}   iff upscaled | resampled
  source_asset                                      iff overlaid
  source_asset, sources[]                           iff rendered (approval {derived_from: sources})
  s3_key, width, height, bytes, sha256, format, mode   measured by the tool (+ fps, duration_s, codec, sample_rate)
  render {s3_key, width, height, …}, prompt_s3_key, refs   generated images: the render before the fit
  legacy {run_id, run_revision_id?, filename, model, decision?}, legacy_note   legacy only
  approved_at, approval {message_id, label} | {derived_from} | {legacy}   approved only
  libraries {pillow, realesrgan-ncnn-py}

progress:<spec>:covers    stage (concept | select-1x1 | 16x9 | 9x16 | preview | finalize | done), approved {role → key},
                          legacy_report [{role, filename, status, reason?, class?, measured?}]?
publish-scan:<spec>       generation, claim {intent, chat_id, run_id, run_started_at},
                          youtube {verified, as_of, channel_id, public[], scheduled[], private[], unknown[],
                                   nearby_unmatched[], questions?}?,
                          distrokid {state, as_of, title_tokens, rows_read, stated?, reason?, release_date?,
                                     albumuuid?, evidence_s3_key?, question?, …}?
session-request:<KEY>     requested_at, domain   (one per account: the last sign-in request to the owner)
legacy-covers:<spec>      roles {role → {action keep|upscale|regenerate, offer, label, at, filled_by?, legacy, done_at?}},
                          offers [id], upscale_failed {role → {sha256, reason}}?
offer:<spec>:<id>         id, subject (an asset key, or policy:<kind>), subjects?, dest?, text? (the setting text asked about),
                          choices [{label, action, asset?, assets?, factor?, engine?, model?, version?, field?, value?}],
                          offered_at, answer {message_id, author_id, text, at}?, choice?,
                          used_at? (a Redo press made its file), replaced_at? (its file replaced the approved one)
policy:<spec>:<kind>      medium, text, model?, version_field?, version?, option? {field, value}, offer, chosen_at
handoff:<spec>:<dest>     dest, asset, measured, minimum, result (ok | upscaled | re-rendered | refused), at, out
```

`covers:` and `cover:` keys are not part of this contract; the one thing read from them is the model
named by an old cover run, for its covers' provenance.

## Destinations

`references/destinations.md` holds each destination's minimum, target and source.
