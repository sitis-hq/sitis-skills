"""This run's id and start, as the platform states them in `current-task.md` (ADR-666).

Why these tests. Freshness, the scan claim and "this run" in the provenance all hang on the run. The
tool once took the briefing file's time for the start: a rewrite of the same briefing moved it, and a
briefing left unchanged for a new run kept an old one. The platform now writes `Run id` and `Run started
at`; the tool reads only those, and a worker too old to write them is refused by name, never guessed
around.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from release_media.common import Refusal  # noqa: E402
from release_media.context import read_context  # noqa: E402
from test_release_media import RunCase  # noqa: E402

RUN = "55555555-5555-4555-8555-555555555555"
TASK = ("# Create cover images\n\nChat id: `11111111-1111-4111-8111-111111111111`\n"
        "Spec id: `22222222-2222-4222-8222-222222222222`\n{run}Started by: a person (owner)\n")
LINES = f"Run id: `{RUN}`\nRun started at: 2026-12-09T10:00:00.123Z\n"


class RunLines(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.task = self.dir / "current-task.md"

    def test_the_run_and_its_start_are_the_platforms_lines(self):
        self.task.write_text(TASK.format(run=LINES))
        ctx = read_context(str(self.task))
        self.assertEqual((ctx.run_id, ctx.started()), (RUN, "2026-12-09T10:00:00.123Z"))

    def test_a_rewrite_of_the_briefing_never_moves_the_start(self):
        self.task.write_text(TASK.format(run=LINES))
        t = time.time() + 3600
        os.utime(self.task, (t, t))
        self.assertEqual(read_context(str(self.task)).started(), "2026-12-09T10:00:00.123Z")

    def test_nothing_is_written_beside_the_briefing(self):
        self.task.write_text(TASK.format(run=LINES))
        read_context(str(self.task)).started()
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["current-task.md"])

    def test_a_briefing_without_the_lines_is_refused_naming_the_worker(self):
        for lines in ("", f"Run id: `{RUN}`\n", "Run started at: 2026-12-09T10:00:00.123Z\n"):
            self.task.write_text(TASK.format(run=lines))
            with self.assertRaises(Refusal) as got:
                read_context(str(self.task)).started()
            self.assertEqual(got.exception.code, "RUN_START_MISSING")
            self.assertIn("worker", str(got.exception))

    def test_a_start_not_in_utc_is_refused(self):
        self.task.write_text(TASK.format(run=f"Run id: `{RUN}`\nRun started at: 2026-12-09 10:00\n"))
        with self.assertRaises(Refusal):
            read_context(str(self.task)).started()


class OlderWorker(RunCase):
    def test_a_command_that_needs_the_run_refuses_on_an_older_workers_briefing(self):
        r = self.run_()
        task = r.dir / "current-task.md"
        task.write_text("".join(l + "\n" for l in task.read_text().splitlines() if not l.startswith("Run ")))
        code, out = r.cmr("exposure")
        self.assertEqual((code, out["code"]), (2, "RUN_START_MISSING"), out)
        self.assertIn("ADR-666", out["error"])


if __name__ == "__main__":
    unittest.main()
