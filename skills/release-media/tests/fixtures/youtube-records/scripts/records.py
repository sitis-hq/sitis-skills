#!/usr/bin/env python3
"""Stand-in youtube-records `records.py match-uploads`: the test's candidates, over the files it was given.

It answers what `match.json` in the stand-ins' state says, as the real matcher would over the uploads and
records files it is handed, and logs its arguments and the records file's content so a test can see
what the scan gave it.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


state = Path(os.environ["STUB_STATE"])
records = json.loads(Path(opt("--records-file")).read_text())
with open(state / "match-calls.jsonl", "a") as fh:
    fh.write(json.dumps({"argv": args, "records": [r["key"] for r in records]}) + "\n")
match = json.loads((state / "match.json").read_text()) if (state / "match.json").exists() else {}
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731
print(json.dumps({"ok": True, "title": opt("--title"), "audio_seconds": float(opt("--audio-seconds")),
                  "release": opt("--release"), "candidates": match.get("candidates", []),
                  "excluded": match.get("excluded", []), "uploads_sha256": sha(opt("--uploads-file")),
                  "records_sha256": sha(opt("--records-file")), "records_count": len(records)}))
