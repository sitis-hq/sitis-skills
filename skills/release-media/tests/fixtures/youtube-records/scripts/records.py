#!/usr/bin/env python3
"""Stand-in youtube-records `records.py`: `match-uploads` and `publications`, over the files it is given.

`match-uploads` answers what `match.json` in the stand-ins' state says, as the real matcher would over the
uploads, records and publications files it is handed, and logs its arguments and the records file's content
so a test can see what the scan gave it. Like the real one it refuses without `--publications-file`, and a
publication owns the video its platform id names: this release's set makes the candidate its own
(`publication`), another set's moves it to `excluded`. `publications` reads a `list-publications` answer
into facts with the real reader's fields; where an item is (`out`) follows the contract's reading for the
states the tests use.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

args = sys.argv[1:]
SET_KEY = re.compile(r"^(release|mix):([0-9a-f-]{36})$|^(refresh):([0-9a-f-]{36}):([1-9][0-9]*)$")
STATE_OUT = {"proposed": "queued", "changes_requested": "queued", "approved": "queued", "acting": "in_flight",
             "settling": "in_flight", "handed_off": "scheduled", "rejected": "closed", "cancelled": "closed"}
ROLE_FORMATS = {"full-16x9": "long", "mix-long": "long", "short-9x16": "short", "preview-9x16": "short",
                "story-a": "short", "story-b": "short"}


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


def refuse(message):
    print(json.dumps({"ok": False, "error": message}))
    sys.exit(2)


def facts(path):
    doc = json.loads(Path(path).read_text())
    if isinstance(doc, dict) and doc.get("success") is False:
        refuse(f"the list-publications answer is a refusal: {doc.get('error')}")
    inner = doc.get("data") if isinstance(doc, dict) and isinstance(doc.get("data"), dict) else doc
    items = inner.get("publications") if isinstance(inner, dict) else None
    if not isinstance(items, list):
        refuse("not a list-publications answer: it has no publications list")
    out = []
    for item in items:
        m = SET_KEY.match(str(item.get("setKey") or ""))
        if not m:
            refuse(f"a publication with a set key this contract does not know: {item.get('setKey')!r}")
        kind, spec = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        state = item.get("state")
        if state in STATE_OUT:
            where = STATE_OUT[state]
        elif state in ("published", "verified"):
            where = item.get("visibility") or ("public" if item.get("metadata") else "on_platform")
        elif state == "needs_owner":
            # As the contract's NEEDS_OWNER_OUT, coarsely: two reasons say where it is, every other one
            # follows the platform id.
            reason = (item.get("needsOwner") or {}).get("reason")
            where = {"outcome_unknown": "unknown", "published_early": "public"}.get(
                reason, "on_platform" if item.get("platformRef") else "queued")
        else:
            refuse(f"a publication in a state this file does not know, {state!r}")
        ref = item.get("platformRef") or {}
        role = str(item.get("role") or "")
        source = item.get("source") or {}
        out.append({"id": item.get("id"), "set_key": item["setKey"], "set_kind": kind, "spec": spec, "role": role,
                    "destination_id": item.get("destinationId"), "state": state, "out": where,
                    "video_id": ref.get("id"), "url": ref.get("url"),
                    "format": source.get("format") or ROLE_FORMATS.get(re.sub(r"-[0-9]+$", "", role)),
                    "idea": source.get("idea"), "plan": source.get("plan"),
                    "title": (item.get("metadata") or {}).get("title"),
                    "from_this_step": bool(item.get("fromThisStep")), "cancel_reason": item.get("cancelReason")})
    return out


state = Path(os.environ["STUB_STATE"])
command = args[0]
if command == "publications":
    with open(state / "publications-calls.jsonl", "a") as fh:
        fh.write(json.dumps({"argv": args}) + "\n")
    print(json.dumps({"ok": True, "facts": facts(opt("--file"))}))
    sys.exit(0)

if not opt("--publications-file"):
    refuse("--publications-file is required: save `ai-integration list-publications` (no filter) and pass it")
pubs = facts(opt("--publications-file"))
records = json.loads(Path(opt("--records-file")).read_text())
with open(state / "match-calls.jsonl", "a") as fh:
    fh.write(json.dumps({"argv": args, "records": [r["key"] for r in records],
                         "publications": [f["set_key"] for f in pubs]}) + "\n")
match = json.loads((state / "match.json").read_text()) if (state / "match.json").exists() else {}
release = opt("--release")
candidates, excluded = [], list(match.get("excluded", []))
for c in match.get("candidates", []):
    held = [f for f in pubs if f["video_id"] == c["video_id"]]
    mine = next((f for f in held if f["set_kind"] == "release" and f["spec"] == release), None)
    other = next((f for f in held if not (f["set_kind"] == "release" and f["spec"] == release)), None)
    if other is not None and mine is None:
        excluded.append({"video_id": c["video_id"], "title": c.get("title"),
                         "owned_by": f"publication:{other['set_key']}:{other['role']}"})
        continue
    if mine is not None:
        c = {**c, "publication": {k: mine[k] for k in ("id", "set_key", "role", "state", "out")}}
        if other is not None:  # held here and elsewhere: the real matcher asks it, naming the other holder
            c = {**c, "class": "ask", "also_recorded_by": [f"publication:{other['set_key']}:{other['role']}"]}
        if mine.get("format") == "long":
            c["format"], c["format_from"] = "long", "publication"
    candidates.append(c)
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731
print(json.dumps({"ok": True, "title": opt("--title"), "audio_seconds": float(opt("--audio-seconds")),
                  "release": release, "candidates": candidates, "excluded": excluded,
                  "uploads_sha256": sha(opt("--uploads-file")),
                  "publications_sha256": sha(opt("--publications-file")), "publications_count": len(pubs),
                  "records_sha256": sha(opt("--records-file")), "records_count": len(records)}))
