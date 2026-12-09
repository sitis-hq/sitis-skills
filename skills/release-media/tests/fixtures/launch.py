"""Runs `cmr.py` with the platform's binaries pointed at the stand-ins.

The tool runs `ai-integration` and `s3` from their fixed paths in the worker's image, never from PATH;
a test cannot write there, so it starts the tool through this launcher, which names the stand-ins in
the tool's own table. An agent could write such a launcher too: that is the deliberate bypass the
tool does not claim to stop (CONTRACT.md, "What is not enforced").
"""
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
cmr = Path(sys.argv[1])
sys.path.insert(0, str(cmr.parent.parent / "lib"))
from release_media import proc  # noqa: E402

proc.BINARIES = {**getattr(proc, "BINARIES", {}), "ai-integration": str(HERE / "bin" / "ai-integration"),
                 "s3": str(HERE / "bin" / "s3")}
# The wording is confirmed (the dry scan of 2026-12-09); a test that reads as before a confirmation says so.
from release_media import distrokid  # noqa: E402
import os  # noqa: E402
if (Path(os.environ.get("STUB_STATE", ".")) / "wording-unconfirmed.json").exists():
    distrokid.WORDING = {**distrokid.WORDING, "confirmed": False}
sys.argv = sys.argv[1:]
runpy.run_path(str(cmr), run_name="__main__")
