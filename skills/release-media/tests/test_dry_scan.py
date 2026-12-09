"""`scripts/dry_scan.py`: every release of a project read once, read-only, against the box's own facts.

Why these tests. The dry scan is what settles DistroKid's count wording and checks the matches before 227
goes live; it ships with the skill, so the step that runs it on the box has it at the pinned commit
(review 3, M5). It must show the matches even while the count wording does not parse, which is the case
it exists to settle (M4); take a lone clean entry as the song's listing as the scan does (H6); read only
the claims that name a video (H4); and compare each instance's name with Task 1's title, the title a
release is read under (H5).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))

from test_distrokid import A1, A2, ARTIST, row  # noqa: E402

CHANNEL = "UC" + "b" * 22
S1 = "11111111-1111-4111-8111-111111111111"
S2 = "22222222-0000-4000-8000-000000000002"
RECORDS_PY = HERE / "fixtures" / "youtube-records" / "scripts" / "records.py"


class DryScan(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="dry-scan-"))
        (self.dir / "state").mkdir()
        rec = self.dir / "records"
        rec.mkdir()
        for name in ("publish", "release", "mix", "youtube", "mix-recipe"):
            (rec / f"{name}.json").write_text("[]")
        (rec / "claim-upload.json").write_text(json.dumps([{"key": f"claim:upload:youtube:{S1}:full-16x9",
                                                            "data": {"status": "committed"}}]))
        (self.dir / "channels.json").write_text(json.dumps({"channels": [{"channel_id": CHANNEL}]}))
        (self.dir / "uploads.json").write_text(json.dumps({"channel_id": CHANNEL, "items": [], "videos": [],
                                                           "truncated": False}))
        self.releases([{"spec": S1, "instance_name": "Night Bus", "task_one_title": "Night Bus", "audio_seconds": 200,
                        "release": None},
                       {"spec": S2, "instance_name": "Glass Harbor", "task_one_title": "Paper Moon",
                        "audio_seconds": 200, "release": None}])

    def releases(self, items: list) -> None:
        (self.dir / "releases.json").write_text(json.dumps(items))

    def scan(self, page: dict) -> dict:
        (self.dir / "p1.json").write_text(json.dumps(page))
        argv = [sys.executable, str(SKILL / "scripts" / "dry_scan.py"), "--releases", "releases.json",
                "--channels", "channels.json", "--uploads", "uploads.json", "--records-dir", "records",
                "--mix-stated", "0", "--profile-channel", CHANNEL, "--list-page", "p1.json", "--artist", ARTIST,
                "--records-py", str(RECORDS_PY), "--out", "report.json"]
        p = subprocess.run(argv, cwd=self.dir, capture_output=True, text=True, timeout=120,
                           env={**os.environ, "STUB_STATE": str(self.dir / "state")})
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        return json.loads((self.dir / "report.json").read_text())

    def page(self, count_text: str) -> dict:
        return {"url": "https://distrokid.com/mymusic/", "status": 200, "has_next": False,
                "text": f"My Music\n{ARTIST}\nSign out", "count_text": count_text,
                "rows": [row(A1, "Night Bus"), row(A2, "Paper Moon")]}

    def by_spec(self, report: dict) -> dict:
        return {r["spec"]: r for r in report["releases"]}

    def test_it_ships_with_the_skill(self):
        self.assertTrue((SKILL / "scripts" / "dry_scan.py").is_file())

    def test_matches_are_shown_even_when_the_count_wording_does_not_parse(self):
        rows = self.by_spec(self.scan(self.page("59 items in your catalogue")))
        m = rows[S1]["distrokid_match"]
        self.assertEqual((m["result"], m["candidates"], m["list_whole"]), ("listed", [A1], False))

    def test_a_lone_clean_entry_needs_its_release_page_whatever_the_count(self):
        rows = self.by_spec(self.scan(self.page("59 items in your catalogue")))
        self.assertEqual(rows[S1]["release_page_needed"], A1)
        self.assertNotEqual(rows[S1]["distrokid"]["state"], "absent")

    def test_only_the_claims_that_name_a_video_are_read(self):
        report = self.scan(self.page("You have 2 releases"))
        self.assertEqual(report["records"]["own"], 1)  # the one upload claim

    def test_the_instance_name_is_checked_against_task_ones_title(self):
        report = self.scan(self.page("You have 2 releases"))
        rows = self.by_spec(report)
        self.assertTrue(rows[S1]["title"]["agree"])
        self.assertFalse(rows[S2]["title"]["agree"])
        self.assertEqual([d["spec"] for d in report["title_diffs"]], [S2])
        self.assertEqual(rows[S2]["title"]["read_under"], "Paper Moon")  # Task 1's, as a real scan asks to


if __name__ == "__main__":
    unittest.main()
