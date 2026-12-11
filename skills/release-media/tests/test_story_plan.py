"""`cmr.py story-plan`: when the two story Shorts of a release go out.

Why these tests. The story Shorts are the full video's second wave: their week is the later of the
release date and the full video's public day, + 7 days, never in the past, and there is none while the
full video is neither public nor scheduled (`MAIN_VIDEO_MISSING`). A run its dependency started takes a
new release's slots itself and tells the owner; a run he started puts them to him as buttons. For a song
whose story week has passed the owner may still start the step: it must not refuse for the past date,
must not make story Shorts the channel already has (read from the channel in this run, never concluded
from records), must ask about a Short it cannot tell, and must propose slots that are still ahead. A
run started by a schedule proposes nothing for such a song.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_scan import PROFILE_TEMPLATE, SCAN_KEY, SPEC, ScanCase, ScanRun  # noqa: E402

OTHER = "44444444-0000-4000-8000-000000000044"
FAR = "9999-12-31T23:59:59.000Z"
# The release's full video, public long ago (a song long out).
FULL = {"video_id": "ffffffffff1", "format": "long", "published_at": "2026-02-27T15:00:00Z", "title": "Night Bus"}


def short(vid: str, *, story: bool, title: str = "Night Bus", status: str = "public") -> dict:
    return {"video_id": vid, "format": "short", "published_at": "2026-02-23T19:42:41Z", "title": title,
            "story": story, "class": "short", **({"publish_at": "2027-01-01T00:00:00Z"} if status == "scheduled" else {})}


class StoryCase(ScanCase):
    def story_run(self, date: str, *, who: str = "person") -> ScanRun:
        r = self.scan_run(who=who)
        r.held(date, "committed")
        r.setting("MUSIC_STORY_SHORTS_DAYS", "Tue,Fri", locked=False)
        return r

    def youtube(self, r: ScanRun, public: list | None = None, scheduled: list | None = None, as_of: str = FAR,
                full: dict | None = FULL) -> None:
        """The channel read in this run; by default the release's full video is public on it."""
        public = list(public or [])
        if full is not None and not any(v.get("format") == "long" for v in public + list(scheduled or [])):
            public.append(full)
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "youtube": {
            "verified": True, "as_of": as_of, "public": public, "scheduled": scheduled or [], "private": [],
            "title_tokens": ["night", "bus"]},
            "distrokid": {"state": "live", "as_of": as_of, "title_tokens": ["night", "bus"], "albumuuid": "A1A1A1A1", "release_date": "2026-02-27"}})

    def plan(self, r: ScanRun, *extra: str) -> tuple[int, dict]:
        return r.cmr("story-plan", "--profile-template-id", PROFILE_TEMPLATE, *extra)


class NewRelease(StoryCase):
    def test_a_short_songs_full_video_read_as_a_short_by_an_older_scan_still_anchors_the_story_shorts(self):
        # A 150 s full video is under YouTube's Short limit; a scan made before the format came from the
        # records held it as a Short, and the story Shorts stopped at MAIN_VIDEO_MISSING. The release's
        # record says it is the full video.
        r = self.story_run("2027-01-15")
        self.youtube(r, scheduled=[{"video_id": "ffffffffff1", "format": "short", "publish_at": "2027-01-15T15:00:00Z",
                                    "duration_s": 150}], full=None)
        r.put("publish:ffffffffff1", {"v": 1, "video_id": "ffffffffff1", "release": SPEC, "format": "long",
                                      "title": "x", "source": "Create Music Release"})
        code, out = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        self.assertEqual((code, out.get("mode")), (0, "new"), out)

    def test_the_first_two_rule_days_a_week_after_the_release_at_19_in_the_zone(self):
        r = self.story_run("2027-01-15")  # a Friday
        self.youtube(r, scheduled=[{"video_id": "ffffffffff1", "format": "long", "publish_at": "2027-01-15T15:00:00Z"}])
        r.put(f"release:{OTHER}", {"v": 1, "spec": OTHER, "date": "2027-01-22", "time": "10:00", "title": "Other",
                                   "pitch_ok": False, "status": "held", "held_at": "2026-12-01T00:00:00Z",
                                   "source": "Create Music Release"})
        code, out = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        self.assertEqual((code, out["mode"]), (0, "new"), out)
        # D + 7 = Fri 01-22, another release's date: skipped; then Tue 01-26 and Fri 01-29, 19:00 EST = 00:00Z.
        self.assertEqual([s["publish_at"] for s in out["slots"]], ["2027-01-27T00:00:00Z", "2027-01-30T00:00:00Z"])

    def test_a_run_a_person_started_puts_the_slots_to_him_as_buttons(self):
        r = self.story_run("2027-01-15")
        self.youtube(r, scheduled=[{"video_id": "ffffffffff1", "format": "long", "publish_at": "2027-01-15T15:00:00Z"}])
        code, out = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        self.assertEqual((code, out["mode"], out["action"]), (0, "new", "propose"), out)
        self.assertTrue(any(c["action"] == "confirm-slots" for c in out["choices"]))

    def test_a_run_its_dependency_started_sets_the_rule_slots_and_tells_the_owner(self):
        # The owner's decision (N-M6): a scheduled run waits for no press; it takes the rule's slots, says
        # which, and that he can move them on YouTube until they go out.
        r = self.story_run("2027-01-15", who="schedule")
        self.youtube(r, scheduled=[{"video_id": "ffffffffff1", "format": "long", "publish_at": "2027-01-15T15:00:00Z"}])
        code, out = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        self.assertEqual((code, out["action"], out["confirmed"]), (0, "set", True), out)
        self.assertEqual(out["slots"], ["2027-01-23T00:00:00Z", "2027-01-27T00:00:00Z"])
        said = r.messages()[-1]
        self.assertIn("2027-01-22 19:00", said["text"])
        self.assertIn("2027-01-26 19:00", said["text"])
        self.assertIn("move them on YouTube", said["text"])
        # The platform refuses a message without buttons (plain text is the agent's reply), so the note
        # carries one button, which also keeps the owner's way to other dates (review 4, H1).
        self.assertEqual([b["label"] for b in said["buttons"]], [f"Other dates · {out['offer']}"])

    def test_other_dates_pressed_on_set_slots_reopens_the_choice_in_the_owners_run(self):
        r = self.story_run("2027-01-15", who="schedule")
        self.youtube(r, scheduled=[{"video_id": "ffffffffff1", "format": "long", "publish_at": "2027-01-15T15:00:00Z"}])
        _, out = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        r.replies(f"Other dates · {out['offer']}")
        # A later scheduled run does not set them again over his press: only he can name the dates.
        code, got = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        self.assertEqual((code, got.get("code")), (2, "SCHEDULED_RUN"), got)
        task = r.dir / "current-task.md"
        task.write_text(task.read_text().replace("Started by: a schedule", "Started by: a person"))
        code, got = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        self.assertEqual((code, got["action"]), (0, "other-dates"), got)
        self.assertEqual(got["set_slots"], ["2027-01-23T00:00:00Z", "2027-01-27T00:00:00Z"])

    # The slots set by the rule travel with the owner's own dates: his proposal carries them, his press
    # answers "move", and a run that ends before he presses leaves his proposal standing (review 5, R5-3).
    def reopened_proposal(self) -> tuple[ScanRun, dict]:
        r = self.story_run("2027-01-15", who="schedule")
        self.youtube(r, scheduled=[{"video_id": "ffffffffff1", "format": "long", "publish_at": "2027-01-15T15:00:00Z"}])
        _, note = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        r.replies(f"Other dates · {note['offer']}")
        task = r.dir / "current-task.md"
        task.write_text(task.read_text().replace("Started by: a schedule", "Started by: a person"))
        self.plan(r, "--now", "2026-12-09T12:00:00Z")
        code, prop = self.plan(r, "--now", "2026-12-09T12:00:00Z", "--slots", "2027-02-02T00:00:00Z,2027-02-05T00:00:00Z")
        self.assertEqual((code, prop["action"]), (0, "propose"), prop)
        return r, prop

    def test_the_owners_confirmed_dates_answer_move_with_the_slots_set(self):
        r, prop = self.reopened_proposal()
        r.replies(next(c["label"] for c in prop["choices"] if c["action"] == "confirm-slots"))
        code, got = self.plan(r, "--now", "2026-12-09T12:00:00Z", "--answers", prop["offer"])
        self.assertEqual((code, got["action"]), (0, "move"), got)
        self.assertEqual(got["slots"], ["2027-02-02T00:00:00Z", "2027-02-05T00:00:00Z"])
        self.assertEqual(got["set_slots"], ["2027-01-23T00:00:00Z", "2027-01-27T00:00:00Z"])

    def test_a_later_run_does_not_supersede_the_owners_pending_proposal(self):
        r, prop = self.reopened_proposal()
        code, nxt = self.plan(r, "--now", "2026-12-09T12:00:00Z")  # the next run he starts, before his press
        self.assertEqual((code, nxt["action"], nxt["offer"]), (0, "waiting", prop["offer"]), nxt)
        r.replies(next(c["label"] for c in prop["choices"] if c["action"] == "confirm-slots"))
        code, got = self.plan(r, "--now", "2026-12-09T12:00:00Z")
        self.assertEqual((code, got["action"]), (0, "move"), got)


class MainVideo(StoryCase):
    """Story Shorts follow the full video, never come before it (the owner's rule): no full video on the
    channel, no story Shorts; and the slots are a week after the later of the release date and the moment
    the full video went public, always ahead."""

    NOW = "2026-12-09T12:00:00Z"  # a Wednesday

    def test_without_the_full_video_on_the_channel_nothing_is_planned(self):
        for date in ("2027-01-15", "2026-02-27"):
            r = self.story_run(date)
            self.youtube(r, full=None)
            code, out = self.plan(r, "--now", self.NOW)
            self.assertEqual((code, out["code"]), (2, "MAIN_VIDEO_MISSING"), (date, out))
            self.assertEqual(r.messages(), [])

    def test_a_past_date_and_a_full_video_public_today_anchor_the_slots_a_week_after_it(self):
        # Released on the distributor in November; the full video went public this morning.
        r = self.story_run("2026-11-01", who="schedule")
        self.youtube(r, full=dict(FULL, published_at="2026-12-09T10:00:00Z"))
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["mode"], out["action"]), (0, "new", "set"), out)
        self.assertEqual(out["slots"], ["2026-12-19T00:00:00Z", "2026-12-23T00:00:00Z"])

    def test_a_full_video_public_after_the_date_moves_the_anchor(self):
        r = self.story_run("2026-11-20")
        self.youtube(r, full=dict(FULL, published_at="2026-12-05T15:00:00Z"))
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["mode"]), (0, "new"), out)
        self.assertEqual([s["publish_at"] for s in out["slots"]], ["2026-12-16T00:00:00Z", "2026-12-19T00:00:00Z"])


class LongOut(StoryCase):
    NOW = "2026-12-09T12:00:00Z"  # a Wednesday

    def test_a_past_date_is_not_a_refusal_and_the_slots_are_the_next_ones_ahead(self):
        r = self.story_run("2026-02-27")
        self.youtube(r, public=[short("aaaaaaaaaa1", story=False, title="Night Bus (Official Video)") | {"format": "long"}])
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["mode"], out["action"]), (0, "long-out", "propose"), out)
        self.assertEqual([s["publish_at"] for s in out["slots"]], ["2026-12-12T00:00:00Z", "2026-12-16T00:00:00Z"])

    def test_todays_slot_counts_while_its_hour_is_ahead(self):
        r = self.story_run("2026-02-27")
        self.youtube(r)
        code, out = self.plan(r, "--now", "2026-12-11T20:00:00Z")  # Fri 15:00 in New York
        self.assertEqual(out["slots"][0]["publish_at"], "2026-12-12T00:00:00Z")
        code, out = self.plan(r, "--now", "2026-12-12T00:30:00Z")  # Fri 19:30: today's slot has passed
        self.assertEqual(out["slots"][0]["publish_at"], "2026-12-16T00:00:00Z")

    def test_story_shorts_on_the_channel_stop_the_step(self):
        r = self.story_run("2026-02-27")
        self.youtube(r, scheduled=[short("aaaaaaaaaa2", story=True, title="Night Bus (Story)", status="scheduled")])
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["action"]), (0, "stop"))
        self.assertEqual(out["existing"][0]["video_id"], "aaaaaaaaaa2")
        self.assertIn("https://www.youtube.com/watch?v=aaaaaaaaaa2", out["existing"][0]["link"])

    def test_a_short_without_the_marker_is_asked_never_decided(self):
        r = self.story_run("2026-02-27")
        self.youtube(r, public=[short("aaaaaaaaaa3", story=False)])
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["action"]), (0, "ask"), out)
        labels = {(c["subject"], c["action"]): c["label"] for c in out["choices"]}
        r.replies(labels[("aaaaaaaaaa3", "not-story")])
        code, out = self.plan(r, "--now", self.NOW, "--answers", out["offer"])
        self.assertEqual((code, out["action"]), (0, "propose"), out)

    def test_a_short_the_owner_calls_a_story_short_stops_the_step(self):
        r = self.story_run("2026-02-27")
        self.youtube(r, public=[short("aaaaaaaaaa3", story=False)])
        _, asked = self.plan(r, "--now", self.NOW)
        r.replies(next(c["label"] for c in asked["choices"] if c["action"] == "is-story"))
        code, out = self.plan(r, "--now", self.NOW, "--answers", asked["offer"])
        self.assertEqual((code, out["action"]), (0, "stop"))

    def test_the_channel_must_be_read_in_this_run(self):
        r = self.story_run("2026-02-27")
        self.youtube(r, as_of="2026-12-01T00:00:00.000Z")
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["code"]), (2, "SCAN_STALE"))

    def test_a_live_release_without_the_channel_read_is_refused(self):
        # The distributor's "live" makes the release out; whether the channel has story Shorts is still
        # unread, so nothing is proposed.
        r = self.story_run("2026-02-27")
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "distrokid": {
            "state": "live", "as_of": FAR, "title_tokens": ["night", "bus"], "albumuuid": "A1A1A1A1",
            "release_date": "2026-02-27"}})
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["code"]), (2, "EXPOSURE_NOT_VERIFIED"), out)

    def test_unmatched_shorts_near_the_release_are_asked_before_slots(self):
        r = self.story_run("2026-02-27")
        self.youtube(r)
        rec = r.records()[SCAN_KEY]
        rec["youtube"]["nearby_unmatched"] = [{"video_id": "eeeeeeeeee1", "title": "Midnight Drive",
                                               "published_at": "2026-03-01T15:00:00Z", "duration_s": 40}]
        r.put(SCAN_KEY, rec)
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["action"]), (0, "ask"), out)
        self.assertIn("eeeeeeeeee1", {c["subject"] for c in out["choices"]})

    def test_a_scheduled_run_proposes_nothing_for_a_long_out_song(self):
        r = self.story_run("2026-02-27", who="schedule")
        self.youtube(r)
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["code"]), (2, "SCHEDULED_RUN"))

    def test_slots_are_confirmed_only_by_the_owners_press(self):
        r = self.story_run("2026-02-27")
        self.youtube(r)
        code, out = self.plan(r, "--now", self.NOW)
        self.assertEqual((code, out["action"]), (0, "propose"), out)
        confirm = next(c["label"] for c in out["choices"] if c["action"] == "confirm-slots")
        code, got = self.plan(r, "--now", self.NOW, "--answers", out["offer"])
        self.assertEqual((code, got["action"]), (0, "waiting"), got)  # nothing pressed: nothing confirmed
        r.replies(confirm)
        code, got = self.plan(r, "--now", self.NOW, "--answers", out["offer"])
        self.assertEqual((code, got["confirmed"]), (0, True), got)
        self.assertEqual(got["slots"], ["2026-12-12T00:00:00Z", "2026-12-16T00:00:00Z"])

    def test_the_agents_own_slots_are_no_confirmation(self):
        r = self.story_run("2026-02-27")
        self.youtube(r)
        code, out = self.plan(r, "--now", self.NOW, "--confirm-slots", "2026-12-12T00:00:00Z,2026-12-16T00:00:00Z")
        self.assertNotEqual(code, 0)

    def test_dates_the_owner_types_are_put_to_him_as_buttons(self):
        r = self.story_run("2026-02-27")
        self.youtube(r)
        _, first = self.plan(r, "--now", self.NOW)
        r.replies(next(c["label"] for c in first["choices"] if c["action"] == "other-dates"))
        code, got = self.plan(r, "--now", self.NOW, "--answers", first["offer"])
        self.assertEqual((code, got["action"]), (0, "other-dates"), got)
        code, again = self.plan(r, "--now", self.NOW, "--slots", "2026-12-20T00:00:00Z,2026-12-23T00:00:00Z")
        self.assertEqual((code, again["action"]), (0, "propose"), again)
        self.assertIn("2026-12-19 19:00", next(c["label"] for c in again["choices"]
                                                if c["action"] == "confirm-slots"))

    def test_a_confirmed_slot_that_has_passed_is_proposed_again(self):
        r = self.story_run("2026-02-27")
        self.youtube(r)
        _, out = self.plan(r, "--now", self.NOW)
        r.replies(next(c["label"] for c in out["choices"] if c["action"] == "confirm-slots"))
        code, got = self.plan(r, "--now", "2026-12-12T01:00:00Z", "--answers", out["offer"])
        self.assertEqual((code, got["code"]), (2, "SLOT_PASSED"))
        self.assertEqual([s["publish_at"] for s in got["slots"]], ["2026-12-16T00:00:00Z", "2026-12-19T00:00:00Z"])


if __name__ == "__main__":
    unittest.main()
