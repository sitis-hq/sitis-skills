"""`cmr.py publish-plan`: when the full video, the 60 s Short and the 30 s preview go out.

Why these tests. A song can be out on the distributor before its videos are on the channel (its date has
passed, nothing was uploaded). The plan then scheduled every video at the past date, which YouTube
refuses, and the preview announced a premiere that had happened. The owner's rule: once the date has
passed, the full video and the Short go public at once, the full video first; the preview goes out as an
ordinary Short right after them, its description saying the song is out now, with the full video's link,
in place of the premiere's date and time. Before the date nothing changes.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_scan import PROFILE_TEMPLATE, ScanCase  # noqa: E402


class PublishPlan(ScanCase):
    def plan(self, date: str, now: str) -> dict:
        r = self.scan_run()
        r.held(date, "committed")  # 10:00 in America/New_York
        code, out = r.cmr("publish-plan", "--profile-template-id", PROFILE_TEMPLATE, "--now", now)
        self.assertEqual(code, 0, out)
        return out

    def test_before_the_date_every_video_is_scheduled_and_the_preview_premieres(self):
        out = self.plan("2027-01-15", "2026-12-09T12:00:00Z")
        self.assertFalse(out["released"])
        self.assertEqual((out["full"]["publish_at"], out["short"]["publish_at"]),
                         ("2027-01-15T15:00:00Z", "2027-01-15T15:00:00Z"))
        self.assertEqual((out["preview"]["publish_at"], out["preview"]["description"]),
                         ("2027-01-14T00:00:00Z", "premiere"))

    def test_a_passed_preview_slot_before_the_date_goes_out_now_still_as_a_premiere(self):
        out = self.plan("2026-12-11", "2026-12-10T12:00:00Z")
        self.assertFalse(out["released"])
        self.assertEqual((out["preview"]["publish_at"], out["preview"]["description"]), (None, "premiere"))
        self.assertTrue(out["preview"]["now"])

    def test_after_the_date_the_full_and_the_short_go_public_at_once_full_first(self):
        out = self.plan("2026-11-01", "2026-12-09T12:00:00Z")
        self.assertTrue(out["released"])
        self.assertEqual([out["full"]["now"], out["short"]["now"]], [True, True])
        self.assertEqual((out["full"]["publish_at"], out["short"]["publish_at"]), (None, None))
        self.assertEqual(out["order"], ["full", "short", "preview"])

    def test_after_the_date_the_preview_is_an_ordinary_short_saying_out_now(self):
        out = self.plan("2026-11-01", "2026-12-09T12:00:00Z")
        self.assertEqual((out["preview"]["now"], out["preview"]["description"]), (True, "out-now"))

    # Past the date the full video is public at once: a literal [SHORT_URL] line would be public until the
    # patch, and for good when it fails. It goes out without the line, which the patch adds (review 4, M3).
    def test_after_the_date_the_full_video_goes_out_without_the_short_line(self):
        out = self.plan("2026-11-01", "2026-12-09T12:00:00Z")
        self.assertEqual(out["full"]["short_link"], "add-after")

    def test_before_the_date_the_short_line_is_patched_in_before_it_goes_public(self):
        out = self.plan("2027-01-15", "2026-12-09T12:00:00Z")
        self.assertEqual(out["full"]["short_link"], "placeholder")

    def test_the_release_hour_of_today_counts_while_it_is_ahead(self):
        out = self.plan("2026-12-09", "2026-12-09T12:00:00Z")  # 07:00 in New York; the release is at 10:00
        self.assertEqual((out["released"], out["full"]["publish_at"]), (False, "2026-12-09T15:00:00Z"))


if __name__ == "__main__":
    unittest.main()
