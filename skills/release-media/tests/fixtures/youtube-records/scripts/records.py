#!/usr/bin/env python3
"""Stand-in youtube-records `records.py`: `publications`, over the `list-publications` answer it is given.

It reads the answer into facts with the real reader's fields; where an item is (`out`) follows the
contract's reading for the states the tests use, and each call is logged so a test can see it was read.
"""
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

refuse(f"a command this stand-in does not answer: {command}")
