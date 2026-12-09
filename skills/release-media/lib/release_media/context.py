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
# The run's own id and start, written by the platform since ADR-666: UTC, always with Z.
RUN_ID = re.compile(r"^Run id: `([0-9a-f-]{36})`\s*$", re.M)
RUN_STARTED = re.compile(r"^Run started at: (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)\s*$", re.M)
STARTED_BY = re.compile(r"^Started by: a (person|schedule)\b", re.M)
TITLE = re.compile(r"\A# (.+)$", re.M)
# The platform's "Reads from other processes" lines (the recipe's declared reads): each producer's id and
# the count of its memory records in this project when the run started.
READ_LINE = re.compile(r'^- "(.+?)" — process id ([0-9a-f-]{36}): (\d+) memory records and \d+ instances', re.M)


@dataclass(frozen=True)
class RunContext:
    chat_id: str | None
    project_id: str | None
    process_id: str | None
    spec_id: str | None
    started_by: str | None  # "person", "schedule" or None when the line is missing
    # The step's name, the briefing's first line: only "Create cover images" asks about old covers.
    step_title: str | None = None
    # This run's id and start, as the platform states them; None on a worker older than ADR-666.
    run_id: str | None = None
    run_started_at: str | None = None
    # The declared reads: producer name → (process id, its memory records in this project at the run's start).
    reads: tuple[tuple[str, str, int], ...] = ()

    def need(self, *names: str) -> None:
        missing = [n for n in names if not getattr(self, n)]
        if missing:
            raise Refusal(
                "RUN_CONTEXT_MISSING",
                f"current-task.md has no {', '.join(missing)} line: run this inside a recipe step, "
                "from its working directory",
            )

    def started(self) -> str:
        """When this run started, from the platform's own lines; refused, never guessed, when they are missing.

        Freshness, the scan claim and "this run" all hang on it: the file's time was a guess that a rewrite
        moved and a new run did not.
        """
        if not self.run_id or not self.run_started_at:
            missing = [n for n, v in (("Run id", self.run_id), ("Run started at", self.run_started_at)) if not v]
            raise Refusal("RUN_START_MISSING", f"current-task.md has no {' or '.join(missing)} line (a UTC time "
                          "with Z): the worker that started this run is older than the one this skill needs, which "
                          "states the run's id and start (ADR-666). Deploy the worker, then run the step again")
        return self.run_started_at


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
    run_id, run_started = RUN_ID.search(text), RUN_STARTED.search(text)
    title = TITLE.search(text)
    return RunContext(started_by=started.group(1) if started else None,
                      step_title=title.group(1).strip() if title else None,
                      run_id=run_id.group(1) if run_id else None,
                      run_started_at=run_started.group(1) if run_started else None,
                      reads=tuple((m.group(1), m.group(2), int(m.group(3))) for m in READ_LINE.finditer(text)),
                      **found)
