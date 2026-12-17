#!/usr/bin/env python3
"""The dry scan: every release of one project read against one read of the channel and of DistroKid.

It ships with release-media, so the step that runs it on the box has it at the pinned commit. This script
writes only its own report. It runs youtube-records' `match-uploads` and `publications` (pure, over files) and,
imported from release-media's own `cmr.py` and library, the code a real scan writes with: the uploads
check (`check_uploads`), the same-title rule (`ask_same_title`), the channel's part (`classify_youtube`),
the distributor's list, match and page (`distrokid`), the held-entry rule (`held_elsewhere`),
`exposure.compute` and `check_fresh`, the roles a video already out would be recorded under
(`record_roles`), and the release write (`release_argv`). What went out is read from the publications
(ADR-689), the step's unfiltered `list-publications` answer: its own and the sets of the recipes it reads,
so every release's set. Each release's match is given what a scan of that release reaches, its own set and
the sets that are not a release's (the Mix's, a refresh's), never a sibling release's; no `publish:` record
decides anything, and they stay only as an oracle. The step that runs it is
read-only on trust: it declares only the YouTube token and the DistroKid session (no generation key), its
instruction confines DistroKid to My Music and the release pages, and it hands over the text of every
page it read as a run artifact.

The release list comes from the box (Spec id, the instance's name, Task 1's Title row, the song's measured
length, its release record), never from a list made on a developer machine. Each release is read under the
title a real scan binds (cmr.py `release_title`): Task 1's, which the instance's name and the record's
title must equal; a row where they differ is reported in `title_diffs`, the owner's question in a real
run. The records come from the box too, one file per prefix, each whole (a file of 500 rows, the platform's most in one read, is refused as cut).

Three oracles, only diffed against:
  - the facts the box's records establish (`box_facts`, never an input of the scan): every publish record, every listing a release
    record names, every mix's video, the 13 older `publish:distrokid:<song>` records (listed, with their
    store date; a song key drops a title's apostrophes) and the 7 older `youtube:<Spec id>:<format>`
    rows that name a video (scheduled or public);
  - duplicates across releases: one video or one album found for two releases;
  - a hand-written file of facts known elsewhere (`--oracle`).
And two simulations per row, so the owner's answers and freshness show: "None of these" pressed for the
listed uploads only, and `check_fresh` for an upload and for the story Shorts. Per row the YouTube part
reports `would_confirm` (the one public full video put to the owner's one-button confirmation),
`would_record` (what the real scan records: only that video, `once: confirmed`, since it records nothing
without a press and no other press is simulated) and `role_conflicts` (as the real scan returns them after
that press, marked the same way), both at the project's YouTube destination as the real scan picks it
(`destination_problem` when it cannot).

  dry_scan.py --releases releases.json --channels channels.json --uploads uploads.json \
      --publications-file publications.json --destinations-file destinations.json --records-dir records/ --mix-stated <N> --profile-channel <profile:channel.channel_id> \
      --list-page p1.json [--list-page p2.json …] --artist "<MUSIC_PERFORMER_NAME>" \
      --records-py <youtube-records/scripts/records.py> [--release-media <release-media skill dir>] \
      --out report.json [--release-page <Spec id>=page.json …] [--oracle oracle.json] [--today YYYY-MM-DD] \
      [--recipe-name "<the release recipe's name>"]

publications.json: the step's `ai-integration list-publications` answer, no filter, saved whole
destinations.json: the step's `ai-integration list-destinations` answer, saved whole
records/:      publish.json release.json mix.json claim-upload.json youtube.json (this recipe's memory, one
               `query-template-records --key-prefix <prefix> --limit 500` each, claim-upload.json under
               `claim:upload:`: only an upload's claim names a video) and mix-recipe.json (the Mix recipe's
               whole memory, `--limit 500` without a prefix); --mix-stated is the count the briefing's
               "Reads from other processes" line gives for it
releases.json: [{"spec", "instance_name", "task_one_title" (Task 1's Title row, or null), "audio_seconds",
                 "subgenre" (required, null when there is none: Generate audio's latest passed summary's
                 Subgenre row, else its `audio:<Spec id>:subgenre` record's `subgenre`; the words the real scan
                 gives the matcher to ignore), "release": <release record or null>}];
                 the uploads "nearby" a release centre on its
                 record's date, else its `held_at`, else --today (no field the agent fills)
oracle.json:   {"<Spec id>": {"full_video": <id>, "distrokid_date": "YYYY-MM-DD", "albumuuid": <id>}}  (optional)
"""
import argparse
import importlib.util
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

LISTED = ("live", "scheduled", "in_review", "processing", "needs_fix", "rejected", "taken_down", "unknown")
# One file per prefix read; `claim-upload` is `claim:upload:`, the claims that can name a video (the scan's
# own claims accumulate for good and name none).
OWN_PREFIXES = ("publish", "release", "mix", "claim-upload", "youtube")
QUERY_MAX = 500


def run(cmd: list[str]) -> dict:
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "code": "NOT_JSON", "error": (res.stderr or res.stdout)[:500]}


def load_cmr(skill: Path):
    """release-media's cmr.py as a module: the same functions the scan writes with, nothing re-implemented."""
    sys.path.insert(0, str(skill / "lib"))
    spec = importlib.util.spec_from_file_location("cmr", skill / "scripts" / "cmr.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_records(path: Path) -> list[dict]:
    """One `query-template-records` answer, whole, or an error: never an empty list for a shape not known."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, dict) and "data" in doc:
        doc = doc["data"]
    if isinstance(doc, dict) and isinstance(doc.get("records"), list):
        doc = doc["records"]
    if not isinstance(doc, list) or not all(isinstance(r, dict) and isinstance(r.get("key"), str) for r in doc):
        sys.exit(f"{path} is not a list of {{key, data}} records")
    if len(doc) >= QUERY_MAX:
        sys.exit(f"{path} has {len(doc)} records, the platform's most in one read: it may be cut, and nothing is "
                 "concluded from it")
    return [{"key": r["key"], "data": r.get("data")} for r in doc]


def tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", (text or "").casefold())


def song_key_words(title: str) -> list[str]:
    """A title's words as the older `publish:distrokid:<song>` keys spell them: apostrophes dropped, so
    "Don't Stop" is `dont-stop`, not "don t stop" (`cmr.song_key_words`, for the scan's own use)."""
    return tokens(re.sub(r"['\u2019]", "", title or ""))


def box_facts(records: list[dict]) -> dict:
    """What the box's records already establish, per release and per older song: an independent check."""
    facts: dict[str, dict] = {}
    mix_videos: dict[str, str] = {}
    old_distrokid: dict[str, dict] = {}
    for e in records:
        key, data = str(e.get("key") or ""), e.get("data") if isinstance(e.get("data"), dict) else {}
        parts = key.split(":")
        kind = parts[0]
        if kind == "publish" and len(parts) == 3 and parts[1] == "distrokid":
            # Older runs' DistroKid store date per song (`publish:distrokid:<song>`); the song is a slug.
            old_distrokid[parts[2]] = {"release_saturday": data.get("release_saturday"), "status": data.get("status")}
        elif kind == "publish" and data.get("release") and data.get("video_id"):
            facts.setdefault(data["release"], {}).setdefault("recorded_videos", []).append(data["video_id"])
            if data.get("format") == "long":
                facts[data["release"]].setdefault("recorded_full", []).append(data["video_id"])
        elif kind == "youtube" and len(parts) == 3 and (data.get("videoId") or data.get("video_id")):
            # Older runs' upload state per format, scheduled ones included (`youtube:<Spec id>:<format>`).
            # A row that names no video (`youtube:<Spec id>:state`, the release's stage and dates) is no
            # upload, so it establishes nothing about the channel.
            facts.setdefault(parts[1], {}).setdefault("old_uploads", []).append(
                {"format": parts[2], "privacy": data.get("privacy"), "publishAt": data.get("publishAt"),
                 "video_id": data.get("videoId") or data.get("video_id")})
        elif kind == "release" and data.get("spec"):
            f = facts.setdefault(data["spec"], {})
            if data.get("distributor_state") in LISTED:
                f["listed"] = {"state": data["distributor_state"], "albumuuid": data.get("albumuuid"),
                               "date": data.get("date")}
            if data.get("status"):
                f["release_status"] = data["status"]
        elif kind == "mix" and data.get("video_id"):
            mix_videos[data["video_id"]] = key
    return {"releases": facts, "mix_videos": mix_videos, "old_distrokid": old_distrokid}


def main() -> int:
    p = argparse.ArgumentParser()
    for flag in ("--releases", "--channels", "--uploads", "--publications-file", "--destinations-file",
                 "--records-dir", "--mix-stated",
                 "--profile-channel", "--artist", "--records-py", "--out"):
        p.add_argument(flag, required=True)
    p.add_argument("--release-media", default=str(Path(__file__).resolve().parent.parent),
                   help="the release-media skill (default: the one this script ships in)")
    p.add_argument("--list-page", action="append", required=True)
    p.add_argument("--release-page", action="append", default=[], help="<Spec id>=<captured release page>")
    p.add_argument("--today", help="YYYY-MM-DD the release pages were read (default: today)")
    p.add_argument("--oracle")
    p.add_argument("--recipe-name", help="the release recipe's own name: a release with no Title row is read "
                                         "under its instance's name only when that is not the name the platform gave")
    a = p.parse_args()
    cmr = load_cmr(Path(a.release_media))
    from release_media import distrokid, exposure  # noqa: E402  (the skill's library, put on the path above)
    from release_media.common import Refusal  # noqa: E402

    rdir = Path(a.records_dir)
    own = [r for prefix in OWN_PREFIXES for r in read_records(rdir / f"{prefix}.json")]
    mix = read_records(rdir / "mix-recipe.json")
    if len(mix) < int(a.mix_stated):
        sys.exit(f"the Mix recipe's memory has {len(mix)} records read and {a.mix_stated} stated: not whole")
    records = own + mix
    records_file = Path(a.out).with_name("match-records.json")
    records_file.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    release_records = [e["data"] for e in own if e["key"].startswith("release:") and isinstance(e.get("data"), dict)]
    try:
        facts_all = cmr.publication_facts(a.records_py, a.publications_file)
    except Refusal as err:
        sys.exit(f"{a.publications_file}: {err}")
    destinations = json.loads(Path(a.destinations_file).read_text(encoding="utf-8"))
    if isinstance(destinations, dict) and isinstance(destinations.get("data"), dict):
        destinations = destinations["data"]
    answer = json.loads(Path(a.publications_file).read_text(encoding="utf-8"))
    body = answer["data"] if isinstance(answer, dict) and isinstance(answer.get("data"), dict) else answer

    def reached_by(spec: str) -> Path:
        """The publications a scan of this release reaches: its own set and every set that is not a release's."""
        path = Path(a.out).with_name(f"publications-{spec}.json")
        items = [i for i in body["publications"] if not str(i.get("setKey") or "").startswith("release:")
                 or i.get("setKey") == f"release:{spec}"]
        path.write_text(json.dumps({"publications": items}, ensure_ascii=False), encoding="utf-8")
        return path

    releases = json.loads(Path(a.releases).read_text(encoding="utf-8"))
    uploads = json.loads(Path(a.uploads).read_text(encoding="utf-8"))
    channels = json.loads(Path(a.channels).read_text(encoding="utf-8"))
    now_at = datetime.now(timezone.utc)
    now = now_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    run_started = (now_at - timedelta(seconds=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    today = a.today or now[:10]
    report: dict = {"read_at": now, "records": {"own": len(own), "mix_recipe": len(mix), "mix_stated": int(a.mix_stated)}}

    mine = (channels.get("channels") or [{}])[0]
    lost: list[str] = []
    # As the real scan: what a release's set holds on the platform must be on the list too, and only that
    # is asked about when YouTube no longer has it.
    on_platform = [(str(f["video_id"]), f["spec"]) for f in facts_all if f.get("set_kind") == "release"
                   and f.get("video_id") and f.get("out") in cmr.ON_PLATFORM]
    by_video: dict[str, set[str]] = {}
    for vid, spec in on_platform:
        by_video.setdefault(vid, set()).add(spec)
    try:
        lost = cmr.check_uploads(uploads, mine, a.profile_channel,
                                 list(dict.fromkeys(cmr.recorded_video_ids(own) + [v for v, _ in on_platform])))
        report["channel"] = {"ok": True, "channel_id": mine.get("channel_id"), "stated": mine.get("videos"),
                             "items": len(uploads.get("items") or []), "videos": len(uploads.get("videos") or []), "truncated": uploads.get("truncated")}
        yt_ok = True
    except Refusal as err:
        report["channel"] = {"ok": False, "code": err.code, "error": str(err)}
        yt_ok = False

    pages = [json.loads(Path(f).read_text(encoding="utf-8")) for f in a.list_page]
    listing = distrokid.read_list(pages, a.artist)
    # The owner compares `rows_read` with the releases My Music shows him, and `toggle_text` with the list's
    # button: My Music states no count, so the button's words are what proves the list whole.
    report["listing"] = {"verified": listing["verified"], "reason": listing.get("reason"),
                         "stated": listing.get("stated"), "rows_read": len(listing.get("rows") or []),
                         "toggle_text": listing.get("toggle_text"),
                         "wording_confirmed": bool(distrokid.WORDING.get("confirmed"))}
    # The match is shown on the rows read whether or not the list is proven whole, so one dry scan checks
    # both the list and the matches (review 3, M4); "absent" counts only on a list proven whole.
    rows_for_match = listing.get("rows") or []
    list_whole = bool(listing["verified"])
    title_diffs = []
    release_pages = dict(x.split("=", 1) for x in a.release_page)
    facts = box_facts(records)
    rows = []
    for r in releases:
        spec, release = r["spec"], r.get("release")
        name, first = r.get("instance_name"), r.get("task_one_title")
        named = [t for t in (first, name, (release or {}).get("title")) if t and tokens(t)]
        agree = bool(first) and all(tokens(t) == tokens(first) for t in named)
        candidate = False
        if not first and name and all(tokens(t) == tokens(name) for t in named):
            # As the real scan: with no Title row and no other recorded title, a name that does not look
            # like the platform's is the title as a candidate, bound only when the song is found under it
            # (below); unknown without --recipe-name.
            candidate = agree = a.recipe_name is not None and not cmr.default_instance_name(name, a.recipe_name)
        title = first or name
        if not title or not tokens(title):
            sys.exit(f"{spec}: neither Task 1's title nor the instance's name has words")
        if not agree:
            title_diffs.append({"spec": spec, "instance_name": name, "task_one_title": first,
                                "record_title": (release or {}).get("title")})
        # As the real scan's part: an item whose video YouTube no longer has puts nothing out.
        own_set = [{**f, **({"gone": True} if f.get("video_id") in lost else {})} for f in facts_all
                   if f.get("set_kind") == "release" and f.get("spec") == spec]
        row: dict = {"spec": spec, "title": {"read_under": title, "instance_name": name, "task_one_title": first,
                                             "record_title": (release or {}).get("title"), "agree": agree}}
        yt_part = None
        # The real scan gives the matcher Task 2's Subgenre row, else its subgenre record; a row that does not
        # say would be matched otherwise, so it is refused, never read as "none".
        if "subgenre" not in r:
            sys.exit(f"{spec}: releases.json gives no subgenre (Generate audio's Subgenre row, else its "
                     "audio:<Spec id>:subgenre record, else null)")
        subgenre = cmr.usable_subgenre(r["subgenre"])
        if yt_ok:
            match = run([sys.executable, a.records_py, "match-uploads", "--title", title, "--audio-seconds",
                         str(r["audio_seconds"]), "--release", spec, "--uploads-file", a.uploads,
                         "--publications-file", str(reached_by(spec)),
                         "--records-file", str(records_file), "--performer", a.artist,
                         *(["--ignore", subgenre] if subgenre else [])])
            if match.get("ok") is False:
                row["youtube"] = {"error": match.get("code"), "detail": match.get("error")}
            else:
                match = cmr.ask_same_title(match, cmr.same_title_releases(release_records, spec, title))
                # Nearby uploads centre as the real scan's do (cmr.nearby_anchor): the release record's date,
                # else its `held_at`, else the day of the read. The real scan's third source, the song's asset
                # record, is not read here, and no field the agent fills moves the centre, so two runs over
                # the same records agree (the fourth pass drifted on an agent-filled approval date).
                anchor_s = (release or {}).get("date") or (release or {}).get("held_at") or today
                anchor = datetime.fromisoformat(anchor_s[:10]).replace(tzinfo=timezone.utc)
                try:
                    got = cmr.classify_youtube(match, uploads.get("videos") or [], {}, anchor, spec)
                except Refusal as err:
                    got = None
                    row["youtube"] = {"error": err.code, "detail": str(err)}
            if match.get("ok") is not False and got is not None:
                # As the real scan: a video this release's set holds that YouTube no longer has on the
                # channel is the owner's question about this release, which stays not verified.
                gone = [v for v in lost if spec in by_video.get(v, set())]
                confirm_ids = {c["video_id"] for c in got["confirm"]}
                would = got["to_record"] + cmr.confirmed_records(got)
                # As the real scan: the destination first, then the roles at it alone.
                destination, destination_problem = None, None
                if would:
                    try:
                        destination = cmr.pick_youtube_destination(destinations, own_set)
                    except Refusal as err:
                        destination_problem = {"code": err.code, "error": str(err)}
                roles, conflicts = cmr.record_roles(
                    would, [f for f in own_set if f.get("destination_id") == destination]) if destination else ([], [])
                yt_part = {"verified": not got["questions"] and not got["unknown"] and not gone, "as_of": now,
                           "public": got["public"], "scheduled": got["scheduled"]}
                if gone:
                    row["youtube_question"] = {"recorded_video_gone": gone}
                row["youtube"] = {
                    "public": [v["video_id"] for v in got["public"]],
                    "scheduled": [v["video_id"] for v in got["scheduled"]],
                    "private": [v["video_id"] for v in got["private"]],
                    "unknown": [v["video_id"] for v in got["unknown"]],
                    "questions": [{"video_id": c["video_id"], "class": c.get("class"), "title": c.get("title"),
                                                  **{k: c[k] for k in ("same_title_release", "extra_words")
                                      if c.get(k)}} for c in got["questions"]],
                    # What the step would put to the owner as the one public full video, and what it would
                    # hand to the queue with `record-publication` once he confirms it, as which role; a role
                    # an item not yet out at the same destination holds is the real scan's conflict then. No
                    # other press is simulated, and the real scan records nothing without one.
                    "would_confirm": [c["video_id"] for c in got["confirm"]],
                    "would_record": [{"video_id": c["video_id"], "role": role, "format": c["format"],
                                      **({"once": "confirmed"} if c["video_id"] in confirm_ids else {})}
                                     for c, role in roles],
                    "role_conflicts": [{**x, **({"once": "confirmed"} if x["video_id"] in confirm_ids else {})}
                                       for x in conflicts],
                    **({"destination_problem": destination_problem} if destination_problem else {}),
                    "nearby_unmatched": [v["video_id"] for v in got["nearby_unmatched"]],
                    "formats": {v["video_id"]: v.get("format") for v in got["public"] + got["scheduled"]},
                    "excluded": [e["video_id"] for e in match.get("excluded") or []]}
                if got["questions"]:
                    # The owner presses "None of these" on exactly the listed uploads: what is still out?
                    none = {c["video_id"]: {"action": "none-of-these"} for c in got["questions"]}
                    after = cmr.classify_youtube(match, uploads.get("videos") or [], none, anchor, spec)
                    row["youtube"]["after_none_of_these"] = {
                        k: [v["video_id"] for v in after[k]] for k in ("public", "scheduled", "private", "unknown")}
        dk_part: dict = {"state": "not verified", "reason": listing.get("reason"), "as_of": now,
                         "title_tokens": distrokid.tokens(title)}
        if listing.get("readable"):
            found = distrokid.match(title, a.artist, rows_for_match)
            found = cmr.held_elsewhere(found, release_records, spec, title)
            row["distrokid_match"] = {"result": found["result"], "reasons": found.get("reasons"),
                                      "candidates": [c["albumuuid"] for c in found.get("candidates") or []],
                                      "list_whole": list_whole, "on_confirmed_wording": bool(listing["verified"])}
            have = {r["albumuuid"].lower() for r in listing["rows"]}
            gone = [x for x in cmr.recorded_albums(own, spec, title) if x.lower() not in have] \
                if listing["verified"] else []
            if gone:
                # As the real scan: the owner is asked about this release only, and it stays not verified.
                row["distrokid_question"] = {"recorded_album_not_listed": gone}
                dk_part["reason"] = f"the records give it album {', '.join(gone)}, which My Music does not list: asked"
            elif found["result"] == "absent" and listing["verified"]:
                dk_part = {"state": "absent", "as_of": now, "title_tokens": distrokid.tokens(title)}
            elif found["result"] == "listed":
                entry = found["entry"]
                page_file = release_pages.get(spec)
                if page_file:
                    rel = distrokid.read_release(json.loads(Path(page_file).read_text(encoding="utf-8")),
                                                 a.artist, today)
                    if rel["verified"] and (rel.get("albumuuid") or "").lower() == entry["albumuuid"].lower():
                        dk_part = {**{k: v for k, v in rel.items() if k not in ("verified", "reason") and v is not None},
                                   "as_of": now, "title_tokens": distrokid.tokens(title),
                                   "entry_title": entry["title"], "title": title}
                    else:
                        dk_part["reason"] = rel.get("reason") or "the page read is another album"
                else:
                    dk_part["reason"] = f"listed as {entry['albumuuid']}; its release page is not captured yet"
                    row["release_page_needed"] = entry["albumuuid"]
        found_any = (row.get("distrokid_match") or {}).get("result") in ("listed", "ask") or any(
            (row.get("youtube") or {}).get(k) for k in ("public", "scheduled", "private", "questions"))
        if candidate and not found_any:
            # As the real scan: nothing found under a candidate title is the owner's title question, never
            # "absent" (review 6, R6-1).
            row["title"]["agree"] = False
            title_diffs.append({"spec": spec, "instance_name": name, "task_one_title": first,
                                "record_title": (release or {}).get("title"),
                                "reason": "nothing was found under the instance's name"})
            dk_part = {"state": "not verified", "reason": "the title is asked: nothing was found under the "
                       "instance's name", "as_of": now, "title_tokens": distrokid.tokens(title)}
            if yt_part is not None:
                yt_part["verified"] = False
        row["distrokid"] = {k: dk_part.get(k) for k in ("state", "reason", "albumuuid", "release_date", "upc",
                                                        "isrc", "stores") if dk_part.get(k) is not None}
        scan = {k: v for k, v in (("youtube", yt_part), ("distrokid", dk_part)) if v}
        if yt_part is not None:
            yt_part["title_tokens"] = distrokid.tokens(title)
        exp = exposure.compute(scan, own_set, release, title=title)
        row["out"] = exp["out"]
        if exp["out"] is False and dk_part.get("state") == "absent":
            # The one answer that would let an act through: the owner confirms it against My Music.
            row["not_out_rests_on_absent"] = True
        row["fresh_for"] = {}
        for act in ("upload", "story-shorts", "submit"):
            try:
                ans = exposure.compute(scan, own_set, release, run_started=run_started, title=title)
                exposure.check_fresh(ans, act, run_started)
                # The act's own decision: upload or not (only the full video stops it), submit, ask or listed.
                row["fresh_for"][act] = ans.get(act, "allowed")
            except Refusal as err:
                row["fresh_for"][act] = err.code
        try:
            row["release_write"] = cmr.release_argv(spec, dk_part, release, "<YOUTUBE_PUBLISH_TIME>")
        except Refusal as err:
            row["release_write"] = {"refused": err.code, "error": str(err)}
        rows.append(row)
    report["releases"] = rows

    diffs = []
    for row in rows:
        spec, f = row["spec"], facts["releases"].get(row["spec"]) or {}
        yt = row.get("youtube") or {}
        for vid in f.get("recorded_videos") or []:
            if yt and "error" not in yt and vid not in yt["public"] + yt["scheduled"] + yt["private"]:
                diffs.append({"spec": spec, "what": "a recorded video is not this release's in the scan",
                              "box": vid, "scan": yt})
        # The scan's own reading of a video the records give the release as its full video. The check above
        # sees only whose a video is, and "is it out" takes the record's format over the scan's, so the
        # go-live dry scan listed six released songs as "upload" with no diff: the scan read their recorded
        # full videos, two to three minutes long, as Shorts.
        for vid in f.get("recorded_full") or []:
            if (yt.get("formats") or {}).get(vid) == "short":
                diffs.append({"spec": spec, "what": "the scan reads a recorded full video as a Short", "box": vid,
                              "scan": yt["formats"][vid]})
        for old in f.get("old_uploads") or []:
            ids = (yt.get("public") or []) + (yt.get("scheduled") or [])
            if yt and "error" not in yt and ((old["video_id"] and old["video_id"] not in ids) or not ids):
                diffs.append({"spec": spec, "what": "an older youtube: row says an upload is scheduled or out, and "
                              "the scan has it neither scheduled nor public", "box": old, "scan": yt})
        listed = f.get("listed")
        if listed and row["distrokid"].get("state") not in LISTED:
            diffs.append({"spec": spec, "what": "a release record says it is listed", "box": listed,
                          "scan": row["distrokid"]})
        elif listed and listed.get("albumuuid") and row["distrokid"].get("albumuuid") and \
                listed["albumuuid"].lower() != row["distrokid"]["albumuuid"].lower():
            diffs.append({"spec": spec, "what": "album id", "box": listed["albumuuid"],
                          "scan": row["distrokid"]["albumuuid"]})
        for vid in yt.get("public", []) + [q["video_id"] for q in yt.get("questions", [])]:
            if vid in facts["mix_videos"]:
                diffs.append({"spec": spec, "what": "a mix's video is a candidate", "box": facts["mix_videos"][vid],
                              "scan": vid})
        if row["out"] is False and (f.get("recorded_videos") or listed or f.get("old_uploads")):
            diffs.append({"spec": spec, "what": "not out, and the box's records say it is", "box": f, "scan": False})
    # The older per-song DistroKid records: each song must come back listed, on its store date.
    for slug, old in facts["old_distrokid"].items():
        hits = [row for row in rows if song_key_words(row["title"]["read_under"]) == tokens(slug.replace("-", " "))]
        if len(hits) != 1:
            diffs.append({"song": slug, "what": f"{len(hits)} releases carry this older record's song", "box": old})
            continue
        row = hits[0]
        if row["distrokid"].get("state") not in LISTED:
            diffs.append({"spec": row["spec"], "song": slug, "what": "an older publish:distrokid record says it was "
                          "released, and the scan has it not listed", "box": old, "scan": row["distrokid"]})
        elif old.get("release_saturday") and row["distrokid"].get("release_date") and \
                abs((datetime.fromisoformat(old["release_saturday"][:10]) -
                     datetime.fromisoformat(row["distrokid"]["release_date"])).days) > 1:
            diffs.append({"spec": row["spec"], "song": slug, "what": "store date", "box": old["release_saturday"],
                          "scan": row["distrokid"]["release_date"]})
    # Duplicates: one video or one album found for two releases is N-H1/N-H5's failure, whichever is right.
    seen_video: dict[str, list[str]] = {}
    seen_album: dict[str, list[str]] = {}
    for row in rows:
        yt = row.get("youtube") or {}
        vids = set(yt.get("public", []) + yt.get("scheduled", []) + [q["video_id"] for q in yt.get("questions", [])]
                   + [w["video_id"] for w in yt.get("would_record", [])] + yt.get("would_confirm", []))
        for vid in vids:
            seen_video.setdefault(vid, []).append(row["spec"])
        albums = set((row.get("distrokid_match") or {}).get("candidates") or [])
        if row["distrokid"].get("albumuuid"):
            albums.add(row["distrokid"]["albumuuid"])
        for alb in albums:
            seen_album.setdefault(alb.lower(), []).append(row["spec"])
    dups = [{"video_id": v, "releases": s} for v, s in seen_video.items() if len(s) > 1] + \
        [{"albumuuid": al, "releases": s} for al, s in seen_album.items() if len(s) > 1]
    report["box_fact_diffs"] = diffs
    report["title_diffs"] = title_diffs
    report["duplicates"] = dups
    if a.oracle:
        oracle = json.loads(Path(a.oracle).read_text(encoding="utf-8"))
        odiffs = []
        for row in rows:
            o = oracle.get(row["spec"])
            if not o:
                continue
            yt = row.get("youtube") or {}
            if o.get("full_video") and o["full_video"] not in yt.get("public", []):
                odiffs.append({"spec": row["spec"], "what": "full video", "oracle": o["full_video"], "scan": yt})
            if o.get("distrokid_date") and row["distrokid"].get("release_date") != o["distrokid_date"]:
                odiffs.append({"spec": row["spec"], "what": "DistroKid release date", "oracle": o["distrokid_date"],
                               "scan": row["distrokid"]})
            if o.get("albumuuid") and (row["distrokid"].get("albumuuid") or "").lower() != o["albumuuid"].lower():
                odiffs.append({"spec": row["spec"], "what": "album id", "oracle": o["albumuuid"],
                               "scan": row["distrokid"].get("albumuuid")})
        report["oracle_diffs"] = odiffs
    Path(a.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"releases": len(rows), "channel_ok": report["channel"]["ok"],
                      "listing_verified": listing["verified"], "wording_confirmed": report["listing"]["wording_confirmed"],
                      "rows_read": report["listing"]["rows_read"], "stated": report["listing"]["stated"],
                      "not_out_on_absent": sum(1 for r in rows if r.get("not_out_rests_on_absent")),
                      "box_fact_diffs": len(diffs), "duplicates": len(dups), "title_diffs": len(title_diffs),
                      "oracle_diffs": len(report.get("oracle_diffs") or [])}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
