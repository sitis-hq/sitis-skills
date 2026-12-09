"""Shared state of the stand-in commands: one directory per test, named by STUB_STATE.

The stand-ins replace the run's own commands (through tests/fixtures/launch.py, the run directory's
.tools/bin and PATH); nothing in the tool reads STUB_STATE.
"""
import json
import os
from pathlib import Path

STATE = Path(os.environ["STUB_STATE"])
FIXTURES = Path(__file__).resolve().parent.parent


def load(name, default):
    p = STATE / name
    return json.loads(p.read_text()) if p.exists() else default


def save(name, value):
    (STATE / name).write_text(json.dumps(value, indent=1))


def log(name, entry):
    with open(STATE / name, "a") as fh:
        fh.write(json.dumps(entry) + "\n")
