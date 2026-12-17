"""The owner's links: an old release's posts are recorded from his own links, never from a match.

Why these tests. The scan used to ask "is this the song's video?" about every upload its matcher found, and
the owner had to press through dozens of buttons per release (Dante Ray's dry scan: 63 videos, 3 the matcher
could place). Now a match only counts as out; for an old release whose posts the publishing queue does not
hold, the step asks once for the links, records each link the platform verifies, and takes what he did not
link as never published, which is never asked again. A new release, whose full video the queue holds, is
never asked. A Facebook or Instagram link is not recorded until Meta's reads can verify it.
"""

from __future__ import annotations

import json
import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from test_release_media import RUN_ID, SPEC  # noqa: E402
from test_scan import CHANNEL, OTHER_SPEC, RECORDS_PY, SCAN_KEY, YOUTUBE_DESTINATION, ScanCase, ScanRun, cand, pub  # noqa: E402

PROFILE_TEMPLATE = "55555555-5555-4555-8555-555555555555"
OTHER_RUN_ID = "99999999-9999-4999-8999-999999999999"
THIRD_RUN_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def row(vid: str, seconds: float = 199, orientation: str | None = "horizontal", *, channel: str = CHANNEL,
        title: str = "Night Bus", privacy: str = "public", upload_status: str = "processed") -> dict:
    """One `data_api.py videos --with-files` row."""
    return {"video_id": vid, "channel_id": channel, "title": title, "duration_s": seconds, "privacy": privacy,
            "upload_status": upload_status, "publish_at": None, "orientation": orientation,
            "orientation_from": "file" if orientation else None}


def flags(argv: list[str]) -> dict[str, str]:
    return dict(zip(argv[0::2], argv[1::2]))


class Links(ScanCase):
    def scan(self, r: ScanRun, candidates: list[dict], **kw) -> tuple[int, dict]:
        return r.cmr("scan", "youtube", *r.youtube_files(candidates, **kw))

    def links(self, r: ScanRun, offer: str, videos: list[dict] | None = None, missing: tuple[str, ...] = ()
              ) -> tuple[int, dict]:
        args = ["scan", "links", "--offer", offer, "--profile-template-id", PROFILE_TEMPLATE,
                "--publications-file", "publications.json", "--records-py", RECORDS_PY]
        if videos is not None:
            (r.dir / "videos.json").write_text(json.dumps({"ok": True, "videos": videos, "missing": list(missing)}))
            args += ["--videos-file", "videos.json"]
        return r.cmr(*args)

    def answer(self, r: ScanRun, out: dict, *typed: str, done: bool = True, now: bool = False) -> None:
        """The owner's messages after the question: what he typed, then his Done press (`now`: at this
        moment, so before a question a later scan sends; otherwise far ahead, after anything)."""
        [choice] = out["links"]["choices"]
        texts = [*typed, *([choice["label"]] if done else [])]
        if now:
            time.sleep(0.01)
            at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            r.replies(*[(t, at) for t in texts])
        else:
            r.replies(*texts)

    def another_run(self, r: ScanRun) -> None:
        """A later run of the step, a person's, which claims the scan anew."""
        self.assertEqual(r.cmr("scan", "end")[0], 0)
        task = r.dir / "current-task.md"
        task.write_text(task.read_text().replace(RUN_ID, OTHER_RUN_ID))
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out.get("scan")), (0, "claimed"), out)

    def another_run_again(self, r: ScanRun) -> None:
        self.assertEqual(r.cmr("scan", "end")[0], 0)
        task = r.dir / "current-task.md"
        task.write_text(task.read_text().replace(OTHER_RUN_ID, THIRD_RUN_ID))
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out.get("scan")), (0, "claimed"), out)

    def question(self, r: ScanRun) -> dict:
        offers = [v for k, v in r.records().items() if k.startswith(f"offer:{SPEC}:")
                  and v.get("subject") == "links:youtube"]
        return max(offers, key=lambda o: o["offered_at"])

    # --- When the step asks --------------------------------------------------------------------------

    def test_an_old_release_is_asked_once_for_the_links_of_every_kind_the_queue_holds_nothing_of(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual(code, 0, out)
        self.assertEqual((out["links"]["state"], out["links"]["kinds"]), ("asked", ["full", "preview", "short", "story"]))
        [choice] = out["links"]["choices"]
        self.assertEqual(choice["action"], "links-done")
        [msg] = r.messages()
        # The matched upload is named with its link, so he can paste it; nothing is recorded from the match.
        self.assertIn("https://youtu.be/aaaaaaaaaa1", msg["text"])
        self.assertNotIn("publication_records", out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual(([p["video_id"] for p in part["public"]], part["verified"]), (["aaaaaaaaaa1"], True))
        self.assertEqual(r.cmr("exposure", "--fresh-for", "upload")[1]["upload"], "full-out")
        rec = self.question(r)
        self.assertEqual((rec["kinds"], rec["run"], rec["matched"]["long"]),
                         (["full", "preview", "short", "story"], RUN_ID, ["aaaaaaaaaa1"]))
        # A second scan of the same run sends nothing and hands back the same question to await.
        code, again = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual((code, again["links"]["offer"], again["links"]["state"]), (0, out["links"]["offer"], "open"))
        self.assertEqual(len(r.messages()), 1)

    def test_a_release_out_by_its_date_or_at_the_distributor_is_old_without_a_match(self):
        r = self.begun()
        r.held(date="2026-01-09", status="committed")
        code, out = self.scan(r, [])
        self.assertEqual((code, out["links"]["state"]), (0, "asked"), out)

    def test_a_release_held_for_a_date_to_come_with_nothing_on_the_channel_is_not_asked(self):
        r = self.begun()
        code, out = self.scan(r, [])
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)

    def test_a_release_whose_full_video_the_queue_holds_is_new_and_never_asked(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1", held="full-16x9")],
                              publications=[pub("aaaaaaaaaa1", visibility="public")])
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)

    def test_kinds_the_set_holds_are_not_asked_numbered_and_rejected_proposals_included(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2", "short", seconds=40, held="short-9x16-2")],
                              publications=[pub("aaaaaaaaaa2", "short-9x16-2", state="verified", visibility=None),
                                            pub(None, "story-a", state="rejected")])
        self.assertEqual(code, 0, out)
        self.assertEqual(out["links"]["kinds"], ["full", "preview"])

    def test_a_scheduled_run_asks_nothing(self):
        r = self.begun(who="schedule")
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)
        self.assertEqual([p["video_id"] for p in r.records()[SCAN_KEY]["youtube"]["public"]], ["aaaaaaaaaa1"])

    def test_facebook_and_instagram_are_not_asked_until_metas_reads_can_verify_a_link(self):
        r = self.begun()
        r.save("destinations.json", [{"id": YOUTUBE_DESTINATION, "platform": "youtube", "label": "Channel"},
                                     {"id": "d-fb", "platform": "facebook", "label": "Page"},
                                     {"id": "d-ig", "platform": "instagram", "label": "Account"}])
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual(code, 0, out)
        self.assertNotIn("facebook", " ".join(out["links"]["kinds"]) + r.messages()[0]["text"].lower())

    # --- What a match counts as ------------------------------------------------------------------------

    def test_a_lookalike_of_a_new_release_is_reported_not_out_and_not_asked(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1", "ask", title="Night Bus Home")])
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["public"], [c["video_id"] for c in part["lookalikes"]], part["verified"]),
                         ([], ["aaaaaaaaaa1"], True))

    def test_a_new_releases_lookalike_of_unknown_length_leaves_the_part_not_verified(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1", "ask", seconds=None, fmt="long")])
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual(([c["video_id"] for c in part["unknown"]], part["verified"]), (["aaaaaaaaaa1"], False))

    def test_an_old_releases_lookalike_counts_as_out_until_its_kind_is_answered(self):
        r = self.begun()
        r.held(date="2026-01-09", status="committed")
        code, out = self.scan(r, [cand("aaaaaaaaaa1", "ask", title="Night Bus Home")])
        self.assertEqual(code, 0, out)
        self.assertEqual([p["video_id"] for p in r.records()[SCAN_KEY]["youtube"]["public"]], ["aaaaaaaaaa1"])
        self.assertEqual(self.question(r)["shown"]["long"], ["aaaaaaaaaa1"])
        # Done with no link: the full video was never published, so the lookalike it showed is not the song.
        self.answer(r, out)
        code, out = self.scan(r, [cand("aaaaaaaaaa1", "ask", title="Night Bus Home")])
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["public"], [])
        exp = r.cmr("exposure")[1]
        self.assertEqual((exp["verified"]["youtube"], exp["public"], exp["scheduled"]), (True, [], []))
        # An upload the question did not show (new on the channel since) still counts.
        code, out = self.scan(r, [cand("aaaaaaaaaa1", "ask", title="Night Bus Home"),
                                  cand("aaaaaaaaaa9", "ask", title="Night Bus Live")])
        self.assertEqual([p["video_id"] for p in r.records()[SCAN_KEY]["youtube"]["public"]], ["aaaaaaaaaa9"])

    # --- The answer ---------------------------------------------------------------------------------------

    def test_a_link_is_verified_on_the_channel_and_recorded_as_imported_once_the_owner_presses_done(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        offer = out["links"]["offer"]
        self.answer(r, out, "here it is https://www.youtube.com/watch?v=aaaaaaaaaa1&t=3s")
        code, got = self.links(r, offer)
        self.assertEqual((code, got["state"], got["need_videos"]), (0, "need_videos", ["aaaaaaaaaa1"]), got)
        code, got = self.links(r, offer, [row("aaaaaaaaaa1")])
        self.assertEqual(code, 0, got)
        [argv] = got["publication_records"]
        f = flags(argv)
        self.assertEqual((f["--origin"], f["--outcome"], f["--role"], f["--format"], f["--platform-id"],
                          f["--set-key"], f["--destination-id"]),
                         ("imported", "verified", "full-16x9", "long", "aaaaaaaaaa1", f"release:{SPEC}",
                          YOUTUBE_DESTINATION))
        self.assertEqual(self.question(r)["links"]["checked"], {"aaaaaaaaaa1": "verified"})
        # Recorded: the set holds it, and the next scan, of this run or another, asks nothing more.
        published = [pub("aaaaaaaaaa1", state="verified", visibility=None)]
        code, out = self.scan(r, [cand("aaaaaaaaaa1", held="full-16x9")], publications=published)
        self.assertEqual((code, out["links"]), (0, None), out)
        self.another_run(r)
        code, out = self.scan(r, [cand("aaaaaaaaaa1", held="full-16x9")], publications=published)
        self.assertEqual((code, out["links"], len(r.messages())), (0, None, 1), out)
        # Running the answer again records nothing new.
        code, got = self.links(r, offer, [row("aaaaaaaaaa1")])
        self.assertEqual((got["publication_records"], got["already_recorded"]), ([], ["aaaaaaaaaa1"]))

    def test_nothing_is_recorded_before_done_and_links_after_done_are_no_answer(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1", done=False)
        code, got = self.links(r, out["links"]["offer"], [row("aaaaaaaaaa1")])
        self.assertEqual((code, got["state"], got["publication_records"]), (0, "open", []), got)
        [choice] = out["links"]["choices"]
        r.replies(choice["label"], "a reference for the story: https://youtu.be/bbbbbbbbbb2")
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["state"], got["publication_records"]), (0, "answered", []), got)

    def test_what_he_did_not_link_was_never_published_and_is_never_asked_again(self):
        r = self.begun()
        r.held(date="2026-01-09", status="committed")
        code, out = self.scan(r, [])
        self.answer(r, out)
        code, out = self.scan(r, [])
        self.assertEqual((code, out["links"]), (0, None), out)
        self.another_run(r)
        code, out = self.scan(r, [])
        self.assertEqual((code, out["links"], len(r.messages())), (0, None, 1), out)
        exp = r.cmr("exposure")[1]
        self.assertEqual((exp["verified"]["youtube"], exp["public"], exp["scheduled"]), (True, [], []))

    def test_a_matched_upload_he_did_not_link_keeps_its_kind_out_and_is_not_asked_again(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.answer(r, out)
        self.another_run(r)
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual((code, out["links"], len(r.messages())), (0, None, 1), out)
        self.assertEqual(r.cmr("exposure", "--fresh-for", "upload")[1]["upload"], "full-out")

    def test_an_answer_not_yet_recorded_settles_nothing_and_is_recorded_first(self):
        r = self.begun()
        r.held(date="2026-01-09", status="committed")
        code, out = self.scan(r, [cand("aaaaaaaaaa1", "ask", title="Night Bus Home")])
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1")
        self.another_run(r)
        code, out = self.scan(r, [cand("aaaaaaaaaa1", "ask", title="Night Bus Home")])
        self.assertEqual((code, out["links"]["state"], len(r.messages())), (0, "pending", 1), out)
        self.assertEqual([p["video_id"] for p in r.records()[SCAN_KEY]["youtube"]["public"]], ["aaaaaaaaaa1"])

    def test_a_refused_link_is_asked_again_in_a_later_run_naming_why(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.answer(r, out, "https://youtu.be/cccccccccc3")
        code, got = self.links(r, out["links"]["offer"], [row("cccccccccc3", channel="UC" + "z" * 22)])
        self.assertEqual((got["publication_records"], [x["video_id"] for x in got["refused"]]), ([], ["cccccccccc3"]))
        # Not again in the run that asked: one links question per run.
        code, again = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual(len(r.messages()), 1)
        self.another_run(r)
        code, again = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual((code, again["links"]["state"]), (0, "asked"), again)
        self.assertIn("cccccccccc3: it is on another channel", r.messages()[-1]["text"])

    def test_a_question_whose_message_failed_is_not_recorded_and_the_one_he_has_still_counts(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        first = out["links"]["offer"]
        self.another_run(r)
        r.save("send-fails.json", 1)
        self.assertNotEqual(self.scan(r, [cand("aaaaaaaaaa1")])[0], 0)
        self.assertEqual([k for k in r.records() if k.startswith("offer:")], [f"offer:{SPEC}:{first}"])
        self.assertNotIn("superseded_at", r.records()[f"offer:{SPEC}:{first}"])
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1")
        r.cmr("scan", "begin")
        code, got = self.links(r, first, [row("aaaaaaaaaa1")])
        self.assertEqual((code, len(got["publication_records"])), (0, 1), got)

    def test_a_question_left_open_by_an_earlier_run_is_superseded_by_the_next_run_a_person_starts(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        first = out["links"]["offer"]
        self.another_run(r)
        code, again = self.scan(r, [cand("aaaaaaaaaa1")])
        self.assertEqual((code, again["links"]["state"]), (0, "asked"), again)
        self.assertIn("superseded_at", r.records()[f"offer:{SPEC}:{first}"])
        # A Done pressed on the old question after it was superseded is no answer.
        self.answer(r, out)
        code, got = self.links(r, first)
        self.assertEqual((code, got["state"]), (0, "open"), got)

    def test_a_not_published_answer_survives_a_later_question_that_supersedes_it(self):
        # His Done came after the wait ended, so no run recorded its time; a kind due again later (an
        # imported item cancelled) sends a new question, which must not make the old answer vanish.
        r = self.begun()
        r.held(date="2026-01-09", status="committed")
        code, out = self.scan(r, [], also=("aaaaaaaaaa1",),
                              publications=[pub("aaaaaaaaaa1", "full-16x9", state="verified", visibility=None)])
        self.assertEqual(out["links"]["kinds"], ["preview", "short", "story"])
        self.answer(r, out, now=True)
        self.another_run(r)
        code, out = self.scan(r, [], publications=[pub("aaaaaaaaaa1", "full-16x9", state="cancelled", visibility=None)])
        self.assertEqual((code, out["links"]["kinds"]), (0, ["full"]), out)
        self.another_run_again(r)
        code, out = self.scan(r, [], publications=[pub("aaaaaaaaaa1", "full-16x9", state="cancelled", visibility=None)])
        self.assertEqual((code, out["links"]["kinds"]), (0, ["full"]), out)

    def test_a_link_no_role_can_take_yet_leaves_the_answer_blocked_not_pending(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")], publications=[
            pub(None, "preview-9x16", state="approved", visibility=None)])
        self.answer(r, out, "https://youtu.be/bbbbbbbbbb2")
        code, got = self.links(r, out["links"]["offer"], [row("bbbbbbbbbb2", 30, "vertical")])
        self.assertEqual(len(got["role_conflicts"]), 1)
        code, again = self.scan(r, [cand("aaaaaaaaaa1")], publications=[
            pub(None, "preview-9x16", state="approved", visibility=None)])
        self.assertEqual((code, again["links"]["state"]), (0, "blocked"), again)
        r.save("destinations.json", [])
        code, got = self.links(r, out["links"]["offer"], [row("bbbbbbbbbb2", 30, "vertical")])
        self.assertEqual(self.question(r)["links"]["checked"], {"bbbbbbbbbb2": "destination"})

    def test_a_full_video_proposal_the_owner_rejected_does_not_make_an_old_release_new(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")], publications=[pub(None, "full-16x9", state="rejected")])
        self.assertEqual((code, out["links"]["state"]), (0, "asked"), out)
        # The queue dealt with the full video, so its kind is held; the others are asked.
        self.assertEqual(out["links"]["kinds"], ["preview", "short", "story"])

    def test_each_link_is_refused_for_what_the_platform_says_of_it(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")], publications=[
            pub("eeeeeeeeee5", "mix-long", set_key=f"mix:{OTHER_SPEC}")])
        self.answer(r, out, " ".join(f"https://youtu.be/{v}" for v in (
            "bbbbbbbbbb2", "cccccccccc3", "dddddddddd4", "eeeeeeeeee5", "ffffffffff6", "gggggggggg7", "hhhhhhhhhh8")))
        code, got = self.links(r, out["links"]["offer"], [
            row("cccccccccc3", channel="UC" + "z" * 22), row("dddddddddd4", 120, "horizontal"),
            row("eeeeeeeeee5"), row("ffffffffff6", 400, "horizontal"), row("gggggggggg7", 60, None),
            row("hhhhhhhhhh8", upload_status="failed")], missing=("bbbbbbbbbb2",))
        self.assertEqual(code, 0, got)
        why = {x["video_id"]: x["why"] for x in got["refused"]}
        self.assertIn("no such video", why["bbbbbbbbbb2"])
        self.assertIn("another channel", why["cccccccccc3"])
        self.assertIn("fits no role", why["dddddddddd4"])
        self.assertIn(f"mix:{OTHER_SPEC}", why["eeeeeeeeee5"])
        self.assertIn("fits no role", why["ffffffffff6"])
        self.assertIn("neither its frame", why["gggggggggg7"])
        self.assertIn("failed", why["hhhhhhhhhh8"])
        self.assertEqual(got["publication_records"], [])

    def test_shorts_take_the_story_preview_and_short_roles_and_a_second_one_its_next_number(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")], also=("zzzzzzzzzz0",), publications=[
            pub("zzzzzzzzzz0", "short-9x16", state="verified", visibility=None)])
        self.answer(r, out, "https://youtube.com/shorts/bbbbbbbbbb2 https://youtu.be/cccccccccc3",
                    "https://m.youtube.com/watch?v=dddddddddd4 and https://youtu.be/eeeeeeeeee5")
        code, got = self.links(r, out["links"]["offer"], [
            row("bbbbbbbbbb2", 30, "vertical"), row("cccccccccc3", 60, "vertical"),
            row("dddddddddd4", 59, "square", title="Night Bus (story)"), row("eeeeeeeeee5", 58, "vertical",
                                                                              title="Night Bus (Story) two")])
        self.assertEqual(code, 0, got)
        roles = {flags(a)["--platform-id"]: (flags(a)["--role"], flags(a)["--format"]) for a in got["publication_records"]}
        self.assertEqual(roles, {"bbbbbbbbbb2": ("preview-9x16", "short"), "cccccccccc3": ("short-9x16-2", "short"),
                                 "dddddddddd4": ("story-a", "short"), "eeeeeeeeee5": ("story-b", "short")})

    def test_a_role_an_item_not_yet_out_holds_is_the_owners_conflict(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")], publications=[
            pub(None, "preview-9x16", state="approved", visibility=None)])
        self.answer(r, out, "https://youtu.be/bbbbbbbbbb2")
        code, got = self.links(r, out["links"]["offer"], [row("bbbbbbbbbb2", 30, "vertical")])
        self.assertEqual((got["publication_records"], [c["role"] for c in got["role_conflicts"]]),
                         ([], ["preview-9x16"]), got)

    def test_without_a_youtube_destination_nothing_is_recorded_and_the_owner_is_told(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1")
        r.save("destinations.json", [])
        code, got = self.links(r, out["links"]["offer"], [row("aaaaaaaaaa1")])
        self.assertEqual((code, got["publication_records"], got["destination_problem"]["code"]),
                         (0, [], "DESTINATION_MISSING"), got)

    def test_a_meta_link_is_reported_and_never_recorded(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        self.answer(r, out, "https://www.instagram.com/reel/Cx1/ and https://www.facebook.com/page/videos/123")
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        self.assertEqual([m["recorded"] for m in got["meta_links"]], [False, False])

    def test_an_answer_outside_the_scans_claim_or_to_another_question_is_refused(self):
        r = self.begun()
        code, out = self.scan(r, [cand("aaaaaaaaaa1")])
        r.cmr("scan", "end")
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["code"]), (2, "SCAN_NOT_CLAIMED"), got)


class Shapes(unittest.TestCase):
    """A linked video's role from its length and frame, against a 200-second song (pure)."""

    def shape(self, seconds, orientation, title="Night Bus", song=200):
        import cmr
        return cmr.link_role_shape({"duration_s": seconds, "orientation": orientation, "title": title}, song)

    def test_shapes(self):
        self.assertEqual(self.shape(30, "vertical")[0], {"format": "short", "story": False})
        self.assertEqual(self.shape(60, "square", "Night Bus (story)")[0], {"format": "short", "story": True})
        self.assertEqual(self.shape(200, "horizontal")[0], {"format": "long", "story": False})
        # A short song's full video runs under 180 s and is still the full video when it is landscape.
        self.assertEqual(self.shape(110, "horizontal", song=110)[0], {"format": "long", "story": False})
        # Past a Short's length the frame cannot make it one, so an unstated frame does not matter.
        self.assertEqual(self.shape(200, None)[0], {"format": "long", "story": False})
        self.assertIsNone(self.shape(120, None)[0])
        self.assertIsNone(self.shape(200, "vertical")[0])
        self.assertIsNone(self.shape(None, "horizontal")[0])

    def test_link_forms(self):
        import cmr
        ids, meta = cmr.links_in("https://youtu.be/aaaaaaaaaa1?si=x https://www.youtube.com/watch?feature=share&v="
                                 "bbbbbbbbbb2 youtube.com/shorts/cccccccccc3 https://music.youtube.com/watch?v=dddddd"
                                 "dddd4 https://www.youtube.com/live/eeeeeeeeee5 https://youtu.be/tooshort "
                                 "https://fb.watch/abc/")
        self.assertEqual(ids, ["aaaaaaaaaa1", "bbbbbbbbbb2", "cccccccccc3", "dddddddddd4", "eeeeeeeeee5"])
        self.assertEqual(meta, ["https://fb.watch/abc/"])


if __name__ == "__main__":
    unittest.main()
