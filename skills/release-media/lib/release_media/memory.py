"""The recipe's memory records, read and written only through `ai-integration`.

Every write is conditional when it must not overwrite: a candidate number is taken with
`--if-absent`, an update with `--if-updated-at` the read returned. The platform holds the condition
in one statement, so two steps of one release cannot overwrite each other.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any

from .common import Refusal
from .context import RunContext
from .proc import call, platform


class Conflict(Refusal):
    """A conditional write lost: the record exists already, or changed since it was read."""

    def __init__(self, key: str, message: str):
        super().__init__("RECORD_CONFLICT", f"{key}: {message}")


def get(ctx: RunContext, key: str) -> dict[str, Any] | None:
    ctx.need("process_id", "project_id")
    data = platform(["get-template-record", "--spec-template-id", ctx.process_id, "--project-id",
                     ctx.project_id, "--key", key])
    return data if isinstance(data, dict) and data else None


def query(ctx: RunContext, prefix: str, limit: int = 500) -> list[dict[str, Any]]:
    ctx.need("process_id", "project_id")
    data = platform(["query-template-records", "--spec-template-id", ctx.process_id, "--project-id",
                     ctx.project_id, "--key-prefix", prefix, "--limit", str(limit)])
    if isinstance(data, dict):
        data = data.get("records", [])
    return [r for r in (data or []) if isinstance(r, dict)]


def upsert(ctx: RunContext, key: str, data: dict[str, Any], *, if_absent: bool = False,
           if_updated_at: str | None = None) -> None:
    ctx.need("process_id", "spec_id")
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
        path = fh.name
    try:
        argv = ["ai-integration", "upsert-template-record", "--spec-template-id", ctx.process_id,
                "--spec-id", ctx.spec_id, "--key", key, "--data-file", path]
        if if_absent:
            argv.append("--if-absent")
        if if_updated_at:
            argv += ["--if-updated-at", if_updated_at]
        res = call(argv, timeout=120)
    finally:
        os.unlink(path)
    doc = res.json()
    if res.code == 0 and isinstance(doc, dict) and doc.get("success") is not False:
        return
    err = doc.get("error") if isinstance(doc, dict) else None
    if isinstance(err, dict) and err.get("type") == "ConflictError":
        raise Conflict(key, err.get("message") or "the condition of the write was not met")
    raise Refusal("PLATFORM_REFUSED", f"ai-integration refused the write of {key} (exit {res.code}): "
                  f"{(res.stdout or res.stderr).strip()[:400]}")
