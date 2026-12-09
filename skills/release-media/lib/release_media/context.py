"""The run's own ids and who started it, read from `current-task.md`, which the platform writes for every run.

Nothing here comes from the agent: a chat, a release (Spec id) or a starter typed on the command line
could name another release, so the tool reads them where the platform put them.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from .common import Refusal

LINES = {
    "chat_id": re.compile(r"^Chat id.*?`([0-9a-f-]{36})`", re.M),
    "project_id": re.compile(r"^Project id.*?`([0-9a-f-]{36})`", re.M),
    "process_id": re.compile(r"^Process id.*?`([0-9a-f-]{36})`", re.M),
    "spec_id": re.compile(r"^Spec id.*?`([0-9a-f-]{36})`", re.M),
}
STARTED_BY = re.compile(r"^Started by: a (person|schedule)\b", re.M)


@dataclass(frozen=True)
class RunContext:
    chat_id: str | None
    project_id: str | None
    process_id: str | None
    spec_id: str | None
    started_by: str | None  # "person", "schedule" or None when the line is missing

    def need(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise Refusal(
                "RUN_CONTEXT_MISSING",
                f"current-task.md has no {', '.join(missing)} line: run this inside a recipe step, "
                "from its working directory",
            )


def read_context(task_file: str = "current-task.md") -> RunContext:
    try:
        with open(task_file, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        text = ""
    found = {name: (m.group(1) if (m := rx.search(text)) else None) for name, rx in LINES.items()}
    started = STARTED_BY.search(text)
    # The chat id is also in the environment the platform set; the file wins when both exist.
    found["chat_id"] = found["chat_id"] or os.environ.get("SITIS_CHAT_ID") or None
    return RunContext(started_by=started.group(1) if started else None, **found)
