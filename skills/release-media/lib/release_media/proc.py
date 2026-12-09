"""Running the run's own command-line tools: `ai-integration`, `s3`, `poyo`, `ffprobe`, `vulkaninfo`.

The platform's own (`ai-integration`, `s3`) run from their fixed paths in the worker's image, and a
step's attached CLI (`poyo`) from the run directory's `.tools/bin`, where the platform puts it; never
from PATH. The worker's address they talk to (`AI_SERVICE_URL`) is the one the run was started with:
the outermost ancestor process that carries it, not the command's own environment.

What that holds: a forgotten or inherited value, a PATH or an address set for one command, or a
stand-in earlier on PATH changes nothing. What it does not hold: an agent that sets out to bypass it,
with a launcher of its own that rewrites this table, or with the database's service-role key, which
agents still hold (board issue #176).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .common import Refusal

# The platform's binaries, where the worker's image installs them (its Dockerfile copies them to /usr/local/bin).
BINARIES = {"ai-integration": "/usr/local/bin/ai-integration", "s3": "/usr/local/bin/s3"}
# A step's attached CLIs, relative to the run directory, where the worker links them for the run.
ATTACHED = {"poyo": ".tools/bin/poyo"}
URL_KEY = "AI_SERVICE_URL"


@dataclass(frozen=True)
class Result:
    code: int
    stdout: str
    stderr: str

    def json(self) -> Any:
        try:
            return json.loads(self.stdout)
        except json.JSONDecodeError:
            return None


def _ancestors(pid: int, proc: Path) -> list[int]:
    chain = []
    while pid > 1 and len(chain) < 64:
        chain.append(pid)
        try:
            status = (proc / str(pid) / "status").read_text()
        except OSError:
            break
        m = re.search(r"^PPid:\s*(\d+)", status, re.M)
        pid = int(m.group(1)) if m else 0
    return chain


def _environ(pid: int, proc: Path) -> dict[str, str] | None:
    try:
        raw = (proc / str(pid) / "environ").read_bytes()
    except OSError:
        return None  # another user's process, the worker's own, is not readable and is skipped
    out = {}
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, v = item.split(b"=", 1)
            out[k.decode(errors="replace")] = v.decode(errors="replace")
    return out


def run_value(key: str, proc: Path = Path("/proc")) -> str | None:
    """The value the run was started with: the outermost ancestor process that carries `key`, or None."""
    found: str | None = None
    for pid in _ancestors(os.getppid(), proc):
        env = _environ(pid, proc)
        if env is not None and key in env:
            found = env[key]  # keep climbing: the outermost holder is the run's start
    return found


def _platform_env() -> dict[str, str]:
    url = run_value(URL_KEY)
    if not url:
        raise Refusal("RUN_URL_UNKNOWN", f"no process this command runs under carries {URL_KEY}, so the worker the "
                      "run was given is unknown: run the tool from the step's own terminal, not detached")
    return {**os.environ, URL_KEY: url}


def resolve(argv: list[str]) -> tuple[list[str], dict[str, str] | None]:
    """The binary to run for `argv[0]`, and the environment it gets (None: this process's own)."""
    name = argv[0]
    if name in BINARIES:
        return [BINARIES[name], *argv[1:]], _platform_env()
    if name in ATTACHED:
        return [str(Path.cwd() / ATTACHED[name]), *argv[1:]], None
    return argv, None


def call(argv: list[str], timeout: float | None = None) -> Result:
    name = argv[0]
    argv, env = resolve(argv)
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env)
    except FileNotFoundError:
        raise Refusal("TOOL_MISSING", f"`{name}` is not at {argv[0]}: this tool runs inside a recipe step, from "
                      "its working directory, with the step's CLIs attached") from None
    except subprocess.TimeoutExpired:
        raise Refusal("TOOL_TIMEOUT", f"`{name} {argv[1] if len(argv) > 1 else ''}` did not finish in {timeout} s") from None
    return Result(proc.returncode, proc.stdout, proc.stderr)


def platform(argv: list[str], timeout: float | None = 120) -> Any:
    """An `ai-integration` call whose answer is `{success, data}`; anything else is a refusal."""
    res = call(["ai-integration", *argv], timeout=timeout)
    doc = res.json()
    if res.code != 0 or not isinstance(doc, dict) or doc.get("success") is False:
        err = doc.get("error") if isinstance(doc, dict) else None
        raise Refusal(
            "PLATFORM_REFUSED",
            f"ai-integration {argv[0]} failed (exit {res.code}): "
            f"{json.dumps(err) if err else (res.stdout or res.stderr).strip()[:400]}",
            platform_error=err if isinstance(err, dict) else None,
        )
    return doc.get("data")
