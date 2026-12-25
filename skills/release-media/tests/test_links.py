"""The owner's links: an old release's posts are recorded from his own links, never from a match.

Why these tests. The scan used to ask "is this the song's video?" about every upload its matcher found, and
the owner had to press through dozens of buttons per release (Dante Ray's dry scan: 63 videos, 3 the matcher
could place); then a match only counted as out, and still guessed the song from a title and a length. Now
nothing of the channel is read (the owner, 2026-12-24): for an old release whose posts the publishing queue
does not hold, the step asks once for the links, on YouTube and on the project's Instagram and Facebook,
records each link, and takes what he did not link as never published, which is never asked again. A new
release, whose full video the queue holds, is never asked, unless the owner says it is a new version of a
song already out (no record tells that apart): then the old song's posts are asked for apart, recorded in the
old song's own set, and never close this version's kinds. Instagram and Facebook are asked on their own, a post there being no YouTube kind. A YouTube link is recorded once the platform
verifies it; an Instagram or Facebook one, which no read of the run can verify, is recorded as the owner's
word for him to confirm in Publishing (`outcome_unknown`).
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
from test_scan import (CHANNEL, FACEBOOK_DESTINATION, INSTAGRAM_DESTINATION, META_DESTINATIONS, OTHER_SPEC,  # noqa: E402
                       RECORDS_PY, SCAN_KEY, YOUTUBE_DESTINATION, ScanCase, ScanRun, pub)

PROFILE_TEMPLATE = "55555555-5555-4555-8555-555555555555"
OTHER_RUN_ID = "99999999-9999-4999-8999-999999999999"
THIRD_RUN_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ALL_KINDS = ["full", "preview", "short", "story"]


def row(vid: str, seconds: float = 199, orientation: str | None = "horizontal", *, channel: str = CHANNEL,
        title: str = "Night Bus", privacy: str = "public", upload_status: str = "processed") -> dict:
    """One `data_api.py videos --with-files` row."""
    return {"video_id": vid, "channel_id": channel, "title": title, "duration_s": seconds, "privacy": privacy,
            "upload_status": upload_status, "publish_at": None, "orientation": orientation,
            "orientation_from": "file" if orientation else None}


def flags(argv: list[str]) -> dict[str, str]:
    return dict(zip(argv[0::2], argv[1::2]))


class Links(ScanCase):
    def old(self, **kw) -> ScanRun:
        """An old release: committed, its date passed, nothing of it in the queue; the scan claimed."""
        r = self.begun(**kw)
        r.held(date="2026-01-09", status="committed")
        return r

    def scan(self, r: ScanRun, publications: list[dict] | None = None) -> tuple[int, dict]:
        return r.scan_publications(publications)

    def links(self, r: ScanRun, offer: str, videos: list[dict] | None = None, missing: tuple[str, ...] = ()
              ) -> tuple[int, dict]:
        args = ["scan", "links", "--offer", offer, *r.publications_files(self.published)]
        if videos is not None:
            (r.dir / "videos.json").write_text(json.dumps({"ok": True, "videos": videos, "missing": list(missing)}))
            args += ["--videos-file", "videos.json"]
        return r.cmr(*args)

    published: list[dict] | None = None  # the queue's answer `scan links` is given (`links`)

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

    def another_run(self, r: ScanRun, old: str = RUN_ID, new: str = OTHER_RUN_ID) -> None:
        """A later run of the step, a person's, which claims the scan anew."""
        self.assertEqual(r.cmr("scan", "end")[0], 0)
        task = r.dir / "current-task.md"
        task.write_text(task.read_text().replace(old, new))
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out.get("scan")), (0, "claimed"), out)

    def question(self, r: ScanRun) -> dict:
        offers = [v for k, v in r.records().items() if k.startswith(f"offer:{SPEC}:")
                  and v.get("subject") == "links:youtube"]
        return max(offers, key=lambda o: o["offered_at"])

    def part(self, r: ScanRun) -> dict:
        return r.records()[SCAN_KEY]["youtube"]

    # --- When the step asks --------------------------------------------------------------------------

    def test_an_old_release_is_asked_once_for_the_links_of_every_kind_the_queue_holds_nothing_of(self):
        r = self.old()
        code, out = self.scan(r)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["links"]["state"], out["links"]["kinds"]), ("asked", ALL_KINDS))
        [choice] = out["links"]["choices"]
        self.assertEqual(choice["action"], "links-done")
        [msg] = r.messages()
        # No upload of the channel is named: no step reads the channel.
        self.assertNotIn("youtu.be/", msg["text"])
        self.assertNotIn("publication_records", out)
        # Until he answers, what is out of it on YouTube is not verified.
        self.assertIs(self.part(r)["verified"], False)
        rec = self.question(r)
        self.assertEqual((rec["kinds"], rec["run"]), (ALL_KINDS, RUN_ID))
        self.assertNotIn("matched", rec)
        # A second scan of the same run sends nothing and hands back the same question to await.
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]["offer"], again["links"]["state"]), (0, out["links"]["offer"], "open"))
        self.assertEqual(len(r.messages()), 1)

    def test_the_question_asks_for_the_instagram_and_facebook_posts_where_the_project_has_them(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r)
        self.assertEqual(code, 0, out)
        text = r.messages()[0]["text"]
        self.assertIn("Instagram", text)
        self.assertIn("Facebook", text)
        # Without a Meta destination neither is asked for: no link of either could be recorded.
        r2 = self.old()
        self.scan(r2)
        self.assertNotIn("instagram", r2.messages()[0]["text"].lower())
        self.assertNotIn("facebook", r2.messages()[0]["text"].lower())

    def test_a_release_out_by_its_date_or_at_the_distributor_is_old_without_any_channel_read(self):
        cases = {"committed, its date passed": {"date": "2026-01-09", "status": "committed"},
                 "listed live on the distributor": {"distributor_state": "live"},
                 "listed in review on the distributor": {"distributor_state": "in_review"}}
        for name, rel in cases.items():
            with self.subTest(name):
                r = self.begun()
                rec = r.records()[f"release:{SPEC}"]
                r.put(f"release:{SPEC}", {**rec, **rel})
                code, out = self.scan(r)
                self.assertEqual((code, out["links"]["state"]), (0, "asked"), out)

    def test_a_release_whose_distributor_read_lists_it_or_dates_it_past_is_old(self):
        for dk in ({"state": "live", "release_date": "2026-02-27"},
                   {"state": "scheduled", "release_date": "2026-02-27"}):
            with self.subTest(dk["state"]):
                r = self.begun()
                r.put(SCAN_KEY, {**r.records()[SCAN_KEY], "distrokid": {
                    **dk, "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["night", "bus"], "albumuuid": "A1"}})
                code, out = self.scan(r)
                self.assertEqual((code, out["links"]["state"]), (0, "asked"), out)

    def test_a_post_recorded_from_his_link_makes_the_release_old(self):
        r = self.begun()
        code, out = self.scan(r, [pub("aaaaaaaaaa2", "short-9x16", state="verified", visibility=None)])
        self.assertEqual((code, out["links"]["state"], out["links"]["kinds"]), (0, "asked", ["full", "preview", "story"]))

    def test_a_release_held_for_a_date_to_come_with_nothing_in_the_queue_is_new_and_verified(self):
        r = self.begun()
        # Before the distributor is read in this run, "new" is not known: it may list the song since.
        code, out = self.scan(r)
        self.assertEqual((code, out["links"], r.messages(), self.part(r)["verified"]), (0, None, [], False), out)
        self.assertIn("scan distrokid", out["next"])
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        code, out = r.scan_publications(None, "--not-a-reissue")
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)
        self.assertIs(self.part(r)["verified"], True)

    def test_a_release_whose_full_video_the_queue_holds_is_new_and_never_asked(self):
        r = self.old()
        code, out = self.scan(r, [pub("aaaaaaaaaa1", visibility="public")])
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)
        self.assertIs(self.part(r)["verified"], True)

    def test_a_full_video_the_queue_holds_on_instagram_does_not_make_it_new(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r, [pub(None, "full-16x9", state="proposed", destination=INSTAGRAM_DESTINATION)])
        self.assertEqual((code, out["links"]["state"]), (0, "asked"), out)

    def test_kinds_the_set_holds_on_youtube_are_not_asked_numbered_and_rejected_proposals_included(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r, [pub("aaaaaaaaaa2", "short-9x16-2", state="verified", visibility=None),
                                  pub(None, "story-a", state="rejected"),
                                  pub("r1", "preview-9x16", state="verified", visibility=None,
                                      destination=INSTAGRAM_DESTINATION)])
        self.assertEqual(code, 0, out)
        # A Reel of the preview on Instagram is no YouTube preview: that kind is still asked.
        self.assertEqual(out["links"]["kinds"], ["full", "preview"])

    def test_a_scheduled_run_asks_nothing_and_the_part_stays_not_verified(self):
        r = self.old(who="schedule")
        code, out = self.scan(r)
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)
        self.assertIs(self.part(r)["verified"], False)
        self.assertEqual(r.cmr("exposure")[1]["out"], "not verified")

    # --- The answer ---------------------------------------------------------------------------------------

    def test_a_link_is_verified_on_the_channel_and_recorded_as_imported_once_the_owner_presses_done(self):
        r = self.old()
        code, out = self.scan(r)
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
        # Recorded: the set holds it, and the next scan, of this run or another, asks nothing more; what
        # he did not link was never published, so the part is verified and the full video is out.
        published = [pub("aaaaaaaaaa1", state="verified", visibility=None)]
        code, out = self.scan(r, published)
        self.assertEqual((code, out["links"]), (0, None), out)
        self.assertIs(self.part(r)["verified"], True)
        self.another_run(r)
        code, out = self.scan(r, published)
        self.assertEqual((code, out["links"], len(r.messages())), (0, None, 1), out)
        code, exp = r.cmr("exposure", "--fresh-for", "story-shorts")
        self.assertEqual((code, exp["out"], [p["video_id"] for p in exp["public"]]), (0, True, ["aaaaaaaaaa1"]), exp)
        # Running the answer again records nothing new.
        self.published = published
        code, got = self.links(r, offer, [row("aaaaaaaaaa1")])
        self.assertEqual((got["publication_records"], got["already_recorded"]), ([], ["aaaaaaaaaa1"]))

    def test_nothing_is_recorded_before_done_and_links_after_done_are_no_answer(self):
        r = self.old()
        code, out = self.scan(r)
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1", done=False)
        code, got = self.links(r, out["links"]["offer"], [row("aaaaaaaaaa1")])
        self.assertEqual((code, got["state"], got["publication_records"]), (0, "open", []), got)
        [choice] = out["links"]["choices"]
        r.replies(choice["label"], "a reference for the story: https://youtu.be/bbbbbbbbbb2")
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["state"], got["publication_records"]), (0, "answered", []), got)

    def test_what_he_did_not_link_was_never_published_and_is_never_asked_again(self):
        r = self.old()
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        code, out = self.scan(r)
        self.answer(r, out)
        code, out = self.scan(r)
        self.assertEqual((code, out["links"]), (0, None), out)
        self.assertIs(self.part(r)["verified"], True)
        self.another_run(r)
        code, out = self.scan(r)
        self.assertEqual((code, out["links"], len(r.messages())), (0, None, 1), out)
        exp = r.cmr("exposure")[1]
        self.assertEqual((exp["verified"]["youtube"], exp["public"], exp["scheduled"]), (True, [], []))

    def distrokid_absent(self, r: ScanRun) -> list[str]:
        from test_distrokid import A2, page, row as dk_row
        return r.distrokid_files([page([dk_row(A2, "Paper Moon")])])

    def test_an_answer_not_yet_recorded_settles_nothing_and_is_recorded_first(self):
        r = self.old()
        code, out = self.scan(r)
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1")
        self.another_run(r)
        code, out = self.scan(r)
        self.assertEqual((code, out["links"]["state"], len(r.messages())), (0, "pending", 1), out)
        self.assertIs(self.part(r)["verified"], False)

    def test_a_refused_link_is_asked_again_in_a_later_run_naming_why(self):
        r = self.old()
        code, out = self.scan(r)
        self.answer(r, out, "https://youtu.be/cccccccccc3")
        code, got = self.links(r, out["links"]["offer"], [row("cccccccccc3", channel="UC" + "z" * 22)])
        self.assertEqual((got["publication_records"], [x["video_id"] for x in got["refused"]]), ([], ["cccccccccc3"]))
        # Not again in the run that asked: one links question per run, and the part stays not verified.
        code, again = self.scan(r)
        self.assertEqual(len(r.messages()), 1)
        self.assertIs(self.part(r)["verified"], False)
        self.another_run(r)
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]["state"]), (0, "asked"), again)
        self.assertIn("cccccccccc3: it is on another channel", r.messages()[-1]["text"])

    def test_a_question_whose_message_failed_is_not_recorded_and_the_one_he_has_still_counts(self):
        r = self.old()
        code, out = self.scan(r)
        first = out["links"]["offer"]
        self.another_run(r)
        r.save("send-fails.json", 1)
        self.assertNotEqual(self.scan(r)[0], 0)
        self.assertEqual([k for k in r.records() if k.startswith("offer:")], [f"offer:{SPEC}:{first}"])
        self.assertNotIn("superseded_at", r.records()[f"offer:{SPEC}:{first}"])
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1")
        r.cmr("scan", "begin")
        code, got = self.links(r, first, [row("aaaaaaaaaa1")])
        self.assertEqual((code, len(got["publication_records"])), (0, 1), got)

    def test_a_question_left_open_by_an_earlier_run_is_superseded_by_the_next_run_a_person_starts(self):
        r = self.old()
        code, out = self.scan(r)
        first = out["links"]["offer"]
        self.another_run(r)
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]["state"]), (0, "asked"), again)
        self.assertIn("superseded_at", r.records()[f"offer:{SPEC}:{first}"])
        # A Done pressed on the old question after it was superseded is no answer.
        self.answer(r, out)
        code, got = self.links(r, first)
        self.assertEqual((code, got["state"]), (0, "open"), got)

    def test_a_not_published_answer_survives_a_later_question_that_supersedes_it(self):
        # His Done came after the wait ended, so no run recorded its time; a kind due again later (an
        # imported item cancelled) sends a new question, which must not make the old answer vanish.
        r = self.old()
        code, out = self.scan(r, [pub("aaaaaaaaaa1", "full-16x9", state="verified", visibility=None)])
        self.assertEqual(out["links"]["kinds"], ["preview", "short", "story"])
        self.answer(r, out, now=True)
        self.another_run(r)
        code, out = self.scan(r, [pub("aaaaaaaaaa1", "full-16x9", state="cancelled", visibility=None)])
        self.assertEqual((code, out["links"]["kinds"]), (0, ["full"]), out)
        self.another_run(r, OTHER_RUN_ID, THIRD_RUN_ID)
        code, out = self.scan(r, [pub("aaaaaaaaaa1", "full-16x9", state="cancelled", visibility=None)])
        self.assertEqual((code, out["links"]["kinds"]), (0, ["full"]), out)

    def test_a_link_no_role_can_take_yet_leaves_the_answer_blocked_not_pending(self):
        r = self.old()
        self.published = [pub(None, "preview-9x16", state="approved", visibility=None)]
        code, out = self.scan(r, self.published)
        self.answer(r, out, "https://youtu.be/bbbbbbbbbb2")
        code, got = self.links(r, out["links"]["offer"], [row("bbbbbbbbbb2", 30, "vertical")])
        self.assertEqual(len(got["role_conflicts"]), 1)
        code, again = self.scan(r, self.published)
        self.assertEqual((code, again["links"]["state"]), (0, "blocked"), again)
        self.assertIs(self.part(r)["verified"], False)
        r.save("destinations.json", [])
        code, got = self.links(r, out["links"]["offer"], [row("bbbbbbbbbb2", 30, "vertical")])
        self.assertEqual(self.question(r)["links"]["checked"], {"bbbbbbbbbb2": "destination"})

    def test_a_full_video_proposal_the_owner_rejected_does_not_make_an_old_release_new(self):
        r = self.old()
        code, out = self.scan(r, [pub(None, "full-16x9", state="rejected")])
        self.assertEqual((code, out["links"]["state"]), (0, "asked"), out)
        # The queue dealt with the full video, so its kind is held; the others are asked.
        self.assertEqual(out["links"]["kinds"], ["preview", "short", "story"])

    def test_each_link_is_refused_for_what_the_platform_says_of_it(self):
        r = self.old()
        self.published = [pub("eeeeeeeeee5", "mix-long", set_key=f"mix:{OTHER_SPEC}")]
        code, out = self.scan(r, self.published)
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
        r = self.old()
        self.published = [pub("zzzzzzzzzz0", "short-9x16", state="verified", visibility=None)]
        code, out = self.scan(r, self.published)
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
        r = self.old()
        self.published = [pub(None, "preview-9x16", state="approved", visibility=None)]
        code, out = self.scan(r, self.published)
        self.answer(r, out, "https://youtu.be/bbbbbbbbbb2")
        code, got = self.links(r, out["links"]["offer"], [row("bbbbbbbbbb2", 30, "vertical")])
        self.assertEqual((got["publication_records"], [c["role"] for c in got["role_conflicts"]]),
                         ([], ["preview-9x16"]), got)

    def test_without_a_youtube_destination_nothing_is_recorded_and_the_owner_is_told(self):
        r = self.old()
        code, out = self.scan(r)
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1")
        r.save("destinations.json", [])
        code, got = self.links(r, out["links"]["offer"], [row("aaaaaaaaaa1")])
        self.assertEqual((code, got["publication_records"], got["destination_problem"]["code"]),
                         (0, [], "DESTINATION_MISSING"), got)

    def test_an_answer_outside_the_scans_claim_or_to_another_question_is_refused(self):
        r = self.old()
        code, out = self.scan(r)
        r.cmr("scan", "end")
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["code"]), (2, "SCAN_NOT_CLAIMED"), got)

    # --- Instagram and Facebook ------------------------------------------------------------------------

    def test_a_facebook_reel_is_recorded_on_its_destination_and_an_instagram_post_only_reported(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r)
        self.answer(r, out, "https://www.instagram.com/reel/Cx1AbC_d-9/?igsh=abc and "
                            "https://www.facebook.com/reel/1234567890?s=x")
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual(code, 0, got)
        [argv] = got["publication_records"]
        fb = flags(argv)
        self.assertEqual((fb["--origin"], fb["--destination-id"], fb["--role"], fb["--format"], fb["--set-key"],
                          fb["--platform-id"], fb["--platform-url"]),
                         ("imported", FACEBOOK_DESTINATION, "short-9x16", "short", f"release:{SPEC}", "1234567890",
                          "https://www.facebook.com/reel/1234567890/"))
        # No read of the run can verify a Meta post: it is the owner's word, his to confirm in Publishing.
        self.assertEqual(fb["--outcome"], "outcome_unknown")
        ig, fbl = got["meta_links"]
        self.assertEqual((ig["platform"], ig["recorded"], fbl["platform"], fbl["recorded"]),
                         ("instagram", False, "facebook_page", True))
        self.assertIn("Graph media id", ig["why"])
        # The Instagram link was checked once too (no command resolves it yet), so it waits for nothing.
        checked = self.question(r)["links"]["checked"]
        self.assertEqual((sorted(checked), checked["1234567890"]), (["1234567890", "Cx1AbC_d-9"], "recorded"))
        # Recorded: the answer settles every kind, and nothing is asked again; the Instagram link never
        # kept anything open.
        published = [pub("1234567890", "short-9x16", state="needs_owner", visibility=None,
                         needs_owner="outcome_unknown", destination=FACEBOOK_DESTINATION)]
        code, again = self.scan(r, published)
        self.assertEqual((code, again["links"]), (0, None), again)
        self.assertIs(self.part(r)["verified"], True)
        self.another_run(r)
        self.assertEqual((self.scan(r, published)[1]["links"], len(r.messages())), (None, 1))
        # Until he confirms it, the Reel is neither out nor not out.
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        exp = r.cmr("exposure")[1]
        self.assertEqual((exp["out"], [u["role"] for u in exp["uncertain"]]), ("not verified", ["short-9x16"]))

    def test_a_reel_he_answered_waits_for_scan_links_once_and_never_after(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r)
        self.answer(r, out, "https://www.facebook.com/reel/555")
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]["state"]), (0, "pending"), again)
        r.save("destinations.json", META_DESTINATIONS[:1])  # the Page was removed meanwhile
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((got["publication_records"], got["destination_problem"]["code"]), ([], "DESTINATION_MISSING"))
        self.assertIn("Facebook", got["destination_problem"]["error"])
        # The Reel could not be recorded, which keeps no YouTube kind open: they were never published.
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]), (0, None), again)
        self.assertIs(self.part(r)["verified"], True)

    def test_a_meta_address_that_names_no_reel_is_reported_and_blocks_nothing(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r)
        self.answer(r, out, "my page https://www.instagram.com/nightbus/ and https://www.facebook.com/NightBusPage "
                            "and https://fb.watch/abC1/")
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]), (0, None), again)
        self.assertIs(self.part(r)["verified"], True)
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        self.assertEqual([("why" in m, m["recorded"]) for m in got["meta_links"]], [(True, False)] * 3)

    def test_a_youtube_link_refused_beside_a_recorded_reel_still_keeps_its_kinds_open(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r)
        self.answer(r, out, "https://youtu.be/cccccccccc3 https://www.facebook.com/reel/777")
        code, got = self.links(r, out["links"]["offer"], [row("cccccccccc3", channel="UC" + "z" * 22)])
        self.assertEqual(len(got["publication_records"]), 1)
        published = [pub("777", "short-9x16", state="needs_owner", visibility=None, needs_owner="outcome_unknown",
                         destination=FACEBOOK_DESTINATION)]
        self.scan(r, published)
        self.assertIs(self.part(r)["verified"], False)
        self.another_run(r)
        code, again = self.scan(r, published)
        self.assertEqual((code, again["links"]["state"]), (0, "asked"), again)
        self.assertIn("cccccccccc3: it is on another channel", r.messages()[-1]["text"])

    def test_a_second_reel_takes_the_next_number_beside_the_one_he_linked_before(self):
        # His earlier Reel waits for his confirmation (`outcome_unknown`): it holds its role, and is never
        # a conflict he is told to reject or cancel.
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        self.published = [pub("111", "short-9x16", state="needs_owner", visibility=None,
                              needs_owner="outcome_unknown", destination=FACEBOOK_DESTINATION)]
        code, out = self.scan(r, self.published)
        self.answer(r, out, "https://www.facebook.com/reel/222 https://m.facebook.com/reels/333/")
        code, got = self.links(r, out["links"]["offer"])
        roles = {flags(a)["--platform-id"]: flags(a)["--role"] for a in got["publication_records"]}
        self.assertEqual((roles, got["role_conflicts"]), ({"222": "short-9x16-2", "333": "short-9x16-3"}, []))


    # --- Instagram and Facebook asked on their own ------------------------------------------------------

    def all_youtube_kinds(self) -> list[dict]:
        """Every YouTube kind recorded from his links before: nothing of YouTube is asked any more."""
        return [pub("aaaaaaaaaa1", "full-16x9", state="verified", visibility=None),
                pub("bbbbbbbbbb2", "preview-9x16", state="verified", visibility=None),
                pub("cccccccccc3", "short-9x16", state="verified", visibility=None),
                pub("dddddddddd4", "story-a", state="verified", visibility=None)]

    def test_meta_posts_are_asked_when_every_youtube_kind_is_held(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        held = self.all_youtube_kinds()
        code, out = self.scan(r, held)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["links"]["state"], out["links"]["kinds"], out["links"]["meta"]),
                         ("asked", [], ["instagram", "facebook_page"]), out)
        text = r.messages()[0]["text"]
        self.assertIn("Instagram and Facebook", text)
        self.assertNotIn("on YouTube", text)
        self.assertEqual((self.question(r)["kinds"], self.question(r)["meta"]), ([], ["instagram", "facebook_page"]))
        # Until he answers, what is out is not verified; his Done settles both platforms for good.
        self.assertIs(self.part(r)["verified"], False)
        self.answer(r, out)
        code, again = self.scan(r, held)
        self.assertEqual((code, again["links"]), (0, None), again)
        self.assertIs(self.part(r)["verified"], True)
        self.another_run(r)
        self.assertEqual((self.scan(r, held)[1]["links"], len(r.messages())), (None, 1))

    def test_a_meta_platform_the_set_holds_a_post_on_is_not_asked_and_none_without_a_destination(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r, [*self.all_youtube_kinds(),
                                  pub("1789", "short-9x16", state="verified", visibility=None,
                                      destination=INSTAGRAM_DESTINATION)])
        self.assertEqual((code, out["links"]["kinds"], out["links"]["meta"]), (0, [], ["facebook_page"]), out)
        self.assertNotIn("Instagram", r.messages()[0]["text"])
        # A project with YouTube alone whose kinds are all held is asked nothing.
        r2 = self.old()
        code, out = self.scan(r2, self.all_youtube_kinds())
        self.assertEqual((code, out["links"], r2.messages()), (0, None, []), out)

    def test_a_meta_post_the_queue_only_proposed_or_was_refused_does_not_hold_its_platform(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r, [*self.all_youtube_kinds(),
                                  pub(None, "short-9x16", state="proposed", destination=INSTAGRAM_DESTINATION),
                                  pub(None, "short-9x16", state="rejected", destination=FACEBOOK_DESTINATION)])
        self.assertEqual((code, out["links"]["meta"]), (0, ["instagram", "facebook_page"]), out)

    def test_a_new_release_is_asked_nothing_of_instagram_or_facebook(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r, [pub("aaaaaaaaaa1", visibility="public")])
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)

    # --- A new version of a song already out ------------------------------------------------------------

    def new_release(self) -> ScanRun:
        """A release held for a date to come, the distributor read in this run and not listing it."""
        r = self.begun()
        r.held()
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        return r

    def test_a_new_release_is_verified_only_once_he_said_whether_it_is_a_new_version(self):
        r = self.new_release()
        code, out = self.scan(r)
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)
        self.assertIs(self.part(r)["verified"], False)
        self.assertIn("--reissue-of", out["next"])
        self.assertIn("--not-a-reissue", out["next"])
        code, out = r.scan_publications(None, "--not-a-reissue")
        self.assertEqual((code, out["links"]), (0, None), out)
        self.assertIs(self.part(r)["verified"], True)
        self.assertEqual(r.records()[SCAN_KEY]["reissue"]["of"], None)
        # His word is kept: a later scan of the release, in any run, does not need it again.
        self.another_run(r)
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        code, out = self.scan(r)
        self.assertEqual((code, out["links"]), (0, None), out)
        self.assertIs(self.part(r)["verified"], True)

    OLD_SET = f"release:{OTHER_SPEC}"  # the old song's own release set, from its own run

    def test_a_new_version_asks_for_the_old_songs_posts_and_records_them_in_the_old_songs_set(self):
        r = self.new_release()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = r.scan_publications(None, "--reissue-of", "Night Bus (2019)", "--reissue-set", self.OLD_SET)
        self.assertEqual(code, 0, out)
        # This version is new: nothing of its own media is asked, and it is verified as a new release.
        self.assertEqual(out["links"], None, out)
        self.assertIs(self.part(r)["verified"], True)
        self.assertEqual(out["old_version"]["state"], "asked", out)
        [msg] = r.messages()
        self.assertIn("Night Bus (2019)", msg["text"])
        self.assertEqual(r.records()[SCAN_KEY]["reissue"]["set"], self.OLD_SET)
        # The old song's full video, of its own length, goes to the old song's set under its own name.
        self.answer(r, {"links": out["old_version"]}, "https://youtu.be/aaaaaaaaaa1")
        code, got = self.links(r, out["old_version"]["offer"], [row("aaaaaaaaaa1", 120)])
        self.assertEqual(code, 0, got)
        [argv] = got["publication_records"]
        f = flags(argv)
        self.assertEqual((f["--set-key"], f["--label"], f["--role"], f["--destination-id"]),
                         (self.OLD_SET, "Night Bus (2019)", "full-16x9", YOUTUBE_DESTINATION))
        old_post = [pub("aaaaaaaaaa1", state="verified", visibility=None, set_key=self.OLD_SET)]
        code, again = self.scan(r, old_post)
        self.assertEqual((code, again["links"], again["old_version"]["state"]), (0, None, "answered"), again)
        # The old version's post never closes this release's kinds: its own full video is still to upload.
        exp = r.cmr("exposure", "--fresh-for", "upload")[1]
        self.assertEqual((exp["out"], exp["upload"]), (False, "upload"), exp)
        # Nothing of the old song is asked again in a later run.
        self.another_run(r)
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        code, again = self.scan(r, old_post)
        self.assertEqual((code, len(r.messages())), (0, 1), again)

    def test_without_the_old_songs_set_his_old_links_are_reported_and_recorded_nowhere(self):
        r = self.new_release()
        code, out = r.scan_publications(None, "--reissue-of", "Night Bus (2019)")
        self.assertEqual((code, out["old_version"]["state"]), (0, "asked"), out)
        self.answer(r, {"links": out["old_version"]}, "https://youtu.be/aaaaaaaaaa1")
        code, got = self.links(r, out["old_version"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        [link] = got["old_version_links"]
        self.assertEqual(link["post_id"], "aaaaaaaaaa1")
        self.assertIn("no set of the old song", link["why"])
        code, again = self.scan(r)
        self.assertEqual((code, again["old_version"]["state"]), (0, "answered"), again)
        self.assertIs(self.part(r)["verified"], True)

    def test_a_new_version_whose_new_full_video_the_queue_holds_is_still_asked_for_the_old_songs_posts(self):
        r = self.new_release()
        code, out = r.scan_publications([pub(None, "full-16x9", state="proposed")], "--reissue-of", "Night Bus")
        self.assertEqual((code, out["links"], out["old_version"]["state"]), (0, None, "asked"), out)

    def test_the_two_questions_are_never_open_at_once_so_no_link_answers_both(self):
        # An old release that is also a new version: its own kinds and the old song's posts are asked one
        # after the other, so a link he posts is read by one question only.
        r = self.old()
        code, out = r.scan_publications(None, "--reissue-of", "Night Bus (2019)", "--reissue-set", self.OLD_SET)
        self.assertEqual((code, out["links"]["state"], out["old_version"]["state"]), (0, "asked", "waiting"), out)
        self.assertEqual(len(r.messages()), 1)
        self.answer(r, out, "https://youtu.be/aaaaaaaaaa1")
        code, got = self.links(r, out["links"]["offer"], [row("aaaaaaaaaa1")])
        self.assertEqual([flags(x)["--set-key"] for x in got["publication_records"]], [f"release:{SPEC}"])
        own = [pub("aaaaaaaaaa1", state="verified", visibility=None)]
        code, again = self.scan(r, own)
        self.assertEqual((code, again["links"], again["old_version"]["state"]), (0, None, "asked"), again)
        self.assertEqual(len(r.messages()), 2)
        self.answer(r, {"links": again["old_version"]}, "https://youtu.be/bbbbbbbbbb2")
        self.published = own
        code, got = self.links(r, again["old_version"]["offer"], [row("bbbbbbbbbb2", 120)])
        self.assertEqual([(flags(x)["--set-key"], flags(x)["--platform-id"]) for x in got["publication_records"]],
                         [(self.OLD_SET, "bbbbbbbbbb2")])
        # His old link never reached the release's own question.
        self.assertEqual(sorted(self.question_of(r, out["links"]["offer"])["links"]["checked"]), ["aaaaaaaaaa1"])

    def test_a_question_about_another_old_song_or_set_is_asked_again_and_its_answer_refused(self):
        r = self.new_release()
        code, out = r.scan_publications(None, "--reissue-of", "Night Bus (2019)")
        first = out["old_version"]["offer"]
        self.answer(r, {"links": out["old_version"]}, "https://youtu.be/aaaaaaaaaa1")
        self.links(r, first)
        self.another_run(r)
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        code, out = r.scan_publications(None, "--reissue-of", "Night Bus (2019)", "--reissue-set", self.OLD_SET)
        self.assertEqual((code, out["old_version"]["state"]), (0, "asked"), out)
        self.assertNotEqual(out["old_version"]["offer"], first)
        code, got = self.links(r, first)
        self.assertEqual((code, got["code"]), (2, "OFFER_SUPERSEDED"), got)

    def question_of(self, r: ScanRun, offer: str) -> dict:
        return r.records()[f"offer:{SPEC}:{offer}"]

    def test_a_scheduled_run_which_cannot_ask_him_reads_a_new_release_as_the_queue_holds_it(self):
        r = self.begun(who="schedule")
        r.held()
        self.assertEqual(r.cmr("scan", "distrokid", *self.distrokid_absent(r))[0], 0)
        code, out = self.scan(r)
        self.assertEqual((code, out["next"]), (0, None), out)
        self.assertIs(self.part(r)["verified"], True)

    def test_his_word_on_a_new_version_is_taken_by_scan_publications_alone(self):
        r = self.old()
        code, out = self.scan(r)
        for flag in (["--reissue-of", "Old"], ["--not-a-reissue"]):
            code, got = r.cmr("scan", "links", "--offer", out["links"]["offer"],
                              *r.publications_files(None), *flag)
            self.assertEqual((code, got["code"]), (2, "USAGE"), got)

    def test_his_word_on_a_new_version_is_checked_and_a_dry_run_keeps_it_unwritten(self):
        r = self.new_release()
        for bad in (["--reissue-of", "  "], ["--reissue-of", "X", "--not-a-reissue"],
                    ["--reissue-set", f"release:{OTHER_SPEC}"], ["--reissue-of", "X", "--reissue-set", "release:x"],
                    ["--reissue-of", "X", "--reissue-set", f"release:{SPEC}"]):
            code, out = r.scan_publications(None, *bad)
            self.assertEqual((code, out["code"]), (2, "USAGE"), out)
        code, out = r.cmr("scan", "publications", *r.publications_files(None), "--dry-run", "--reissue-of", "Old")
        self.assertEqual((code, out["dry_run"]), (0, True), out)
        self.assertNotIn("reissue", r.records()[SCAN_KEY])

    # --- Resolving an Instagram link --------------------------------------------------------------------

    IG_LINK = "https://www.instagram.com/reel/Cx1AbC_d-9/?igsh=abc"
    IG_CLEAN = "https://www.instagram.com/reel/Cx1AbC_d-9/"  # what the resolver is given

    def test_an_instagram_link_is_recorded_by_the_post_id_publishing_resolves_it_to(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        r.save("post-resolver.json", {self.IG_CLEAN: self.resolved()})
        code, out = self.scan(r)
        self.answer(r, out, self.IG_LINK)
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]["state"]), (0, "pending"), again)
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual(code, 0, got)
        [argv] = got["publication_records"]
        f = flags(argv)
        self.assertEqual((f["--destination-id"], f["--role"], f["--format"], f["--outcome"], f["--platform-id"],
                          f["--platform-url"]),
                         (INSTAGRAM_DESTINATION, "short-9x16", "short", "outcome_unknown", "17890000000000001",
                          "https://www.instagram.com/reel/Cx1AbC_d-9/"))
        [ig] = got["meta_links"]
        self.assertEqual((ig["recorded"], ig["post_id"]), (True, "17890000000000001"))
        calls = [json.loads(x) for x in (r.state / "resolver-calls.jsonl").read_text().splitlines()]
        self.assertEqual(calls, [["resolve-post-link", "--url", self.IG_CLEAN]])
        published = [pub("17890000000000001", "short-9x16", state="needs_owner", visibility=None,
                         needs_owner="outcome_unknown", destination=INSTAGRAM_DESTINATION)]
        code, again = self.scan(r, published)
        self.assertEqual((code, again["links"]), (0, None), again)
        # Run again, the link is the set's already, and nothing is recorded twice.
        self.published = published
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((got["publication_records"], got["meta_links"][0].get("already_recorded"),
                          got["already_recorded"]), ([], True, ["17890000000000001"]))

    def test_without_the_resolver_an_instagram_link_is_reported_once_and_recorded_nowhere(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = self.scan(r)
        self.answer(r, out, self.IG_LINK)
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        [ig] = got["meta_links"]
        self.assertEqual((ig["platform"], ig["recorded"]), ("instagram", False))
        self.assertIn("resolve-post-link", ig["why"])
        # The command was looked for (its help), and an answer that is the CLI's own help, which names no
        # such command, does not count as the command.
        helps = [json.loads(x) for x in (r.state / "resolver-help.jsonl").read_text().splitlines()]
        self.assertEqual(helps, [["resolve-post-link", "--help"]])
        self.assertFalse((r.state / "resolver-calls.jsonl").exists())
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]), (0, None), again)

    def test_two_links_of_one_instagram_post_are_checked_both_and_keep_nothing_open(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        answer = self.resolved()
        code, out = self.scan(r)
        self.answer(r, out, self.IG_LINK, "https://www.instagram.com/tv/Cother/")
        r.save("post-resolver.json", {self.IG_CLEAN: answer, "https://www.instagram.com/tv/Cother/": answer})
        # The Short's role waits on an item not yet out: a conflict, for both links of the post.
        self.published = [pub(None, "short-9x16", state="proposed", destination=INSTAGRAM_DESTINATION)]
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        self.assertEqual(sorted(self.question(r)["links"]["checked"]), ["Cother", "Cx1AbC_d-9"])
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]), (0, None), again)

    def resolved(self, **kw) -> dict:
        """`resolve-post-link`'s answer for the Instagram Reel of IG_LINK (#742's shape)."""
        return {"destinationId": INSTAGRAM_DESTINATION, "platform": "instagram", "postId": "17890000000000001",
                "url": "https://www.instagram.com/reel/Cx1AbC_d-9/", "inventoryPostId": "17890000000000001",
                "kind": "reel", "inInventory": True, **kw}

    def test_a_resolved_post_is_recorded_on_the_destination_the_answer_names(self):
        second = "d0d0d0d0-0000-4000-8000-00000000000d"
        r = self.old()
        # Two Instagram accounts: no destination could be picked by its platform alone.
        r.save("destinations.json", [*META_DESTINATIONS, {"id": second, "platform": "instagram", "label": "Other",
                                                          "paused": True}])
        r.save("post-resolver.json", {self.IG_CLEAN: self.resolved(destinationId=second, url=None,
                                                                  inventoryPostId="999_1")})
        code, out = self.scan(r)
        self.answer(r, out, self.IG_LINK)
        code, got = self.links(r, out["links"]["offer"])
        [argv] = got["publication_records"]
        f = flags(argv)
        # Its postId is the id recorded, never the statistics' own id; with no url its own address stands.
        self.assertEqual((f["--destination-id"], f["--platform-id"], f["--platform-url"]),
                         (second, "17890000000000001", "https://www.instagram.com/reel/Cx1AbC_d-9/"))

    def test_a_photo_post_or_a_live_one_is_no_release_media_and_is_only_reported(self):
        for kind in ("post", "live", None):
            with self.subTest(kind=kind):
                r = self.old()
                r.save("destinations.json", META_DESTINATIONS)
                r.save("post-resolver.json", {self.IG_CLEAN: self.resolved(kind=kind)})
                code, out = self.scan(r)
                self.answer(r, out, self.IG_LINK)
                code, got = self.links(r, out["links"]["offer"])
                self.assertEqual((code, got["publication_records"]), (0, []), got)
                self.assertIn("not recorded", got["meta_links"][0]["why"])
                self.assertEqual((self.scan(r)[1]["links"]), None)

    def test_a_platform_that_cannot_be_read_now_leaves_the_link_to_check_again(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        r.save("post-resolver.json", {self.IG_CLEAN: {"error": "PUBLICATION_POST_LINK_UNAVAILABLE",
                                                     "message": "Instagram's rate limit: ask later"}})
        code, out = self.scan(r)
        self.answer(r, out, self.IG_LINK)
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        self.assertIn("rate limit", got["meta_links"][0]["why"])
        self.assertIn("scan links", got["next"])
        self.assertNotIn("nothing asks", got["next"])
        # The step goes on meanwhile: the answer waits (blocked), and a later `scan links` checks it again.
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]["state"]), (0, "blocked"), again)
        self.assertIs(self.part(r)["verified"], False)
        r.save("post-resolver.json", {self.IG_CLEAN: {"crash": True}})
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, self.scan(r)[1]["links"]["state"]), (0, "blocked"), got)
        r.save("post-resolver.json", {self.IG_CLEAN: self.resolved()})
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual(len(got["publication_records"]), 1, got)

    def test_a_facebook_reel_goes_to_the_resolver_by_its_clean_address_and_one_it_cannot_find_is_still_recorded(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        clean = "https://www.facebook.com/reel/333/"
        r.save("post-resolver.json", {clean: {"destinationId": FACEBOOK_DESTINATION, "platform": "facebook_page",
                                              "postId": "333", "url": clean, "inventoryPostId": "55_333",
                                              "kind": "reel", "inInventory": True}})
        code, out = self.scan(r)
        # A paused Page's Reel the statistics do not list yet is not found, and its number is its id anyway.
        self.answer(r, out, "see m.facebook.com/reels/333/, and https://www.facebook.com/reel/444.")
        code, got = self.links(r, out["links"]["offer"])
        # Both on the one Page, counted together: the second takes the next number.
        self.assertEqual(sorted((flags(x)["--platform-id"], flags(x)["--role"]) for x in got["publication_records"]),
                         [("333", "short-9x16"), ("444", "short-9x16-2")], got)
        calls = [json.loads(x)[2] for x in (r.state / "resolver-calls.jsonl").read_text().splitlines()]
        self.assertEqual(calls, [clean, "https://www.facebook.com/reel/444/"])

    def test_a_facebook_video_address_is_reported_and_a_short_link_asks_for_the_address_it_opens(self):
        # The resolver's kind of a Facebook video is its address's: it cannot tell a Reel from a long video.
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        r.save("post-resolver.json", {})
        code, out = self.scan(r)
        self.answer(r, out, "https://www.facebook.com/NightBusPage/videos/1234567890/ https://fb.watch/abC1/")
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        video, short = got["meta_links"]
        self.assertIn("facebook.com/reel/", video["why"])
        self.assertIn("address it opens", short["why"])
        self.assertFalse((r.state / "resolver-calls.jsonl").exists())

    def test_a_link_the_resolver_refuses_is_reported_and_keeps_nothing_open(self):
        r = self.old()
        r.save("destinations.json", META_DESTINATIONS)
        r.save("post-resolver.json", {})
        code, out = self.scan(r)
        self.answer(r, out, self.IG_LINK)
        code, got = self.links(r, out["links"]["offer"])
        self.assertEqual((code, got["publication_records"]), (0, []), got)
        self.assertIn("PUBLICATION_POST_LINK_NOT_FOUND", got["meta_links"][0]["why"])
        code, again = self.scan(r)
        self.assertEqual((code, again["links"]), (0, None), again)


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

    def test_meta_post_forms(self):
        import cmr
        reel = cmr.meta_post("https://m.facebook.com/reel/998877?s=1")
        self.assertEqual((reel["platform"], reel["id"], reel["url"], reel["record"]),
                         ("facebook_page", "998877", "https://www.facebook.com/reel/998877/", True))
        for url in ("https://www.instagram.com/reel/Cx1AbC_d-9/", "instagram.com/p/Cnew2",
                    "https://www.instagram.com/nightbus/reel/Cx9/"):
            got = cmr.meta_post(url)
            self.assertEqual((got["platform"], got["record"], got["resolve"]), ("instagram", True, True), url)
        self.assertEqual(cmr.meta_post("https://www.instagram.com/nightbus/reel/Cx9/,")["url"],
                         "https://www.instagram.com/reel/Cx9/")
        for url in ("https://www.facebook.com/NightBusPage/videos/1234567890/", "https://www.facebook.com/watch/?v=5566",
                    "https://fb.watch/abC1/", "https://www.facebook.com/share/v/19xYz/",
                    "https://www.facebook.com/NightBusPage/posts/pfbid02abc"):
            got = cmr.meta_post(url)
            self.assertEqual((got["platform"], got["record"]), ("facebook_page", False), url)
        for url in ("https://www.instagram.com/nightbus/", "https://www.facebook.com/NightBusPage",
                    "https://www.facebook.com/profile.php?id=1"):
            got = cmr.meta_post(url)
            self.assertEqual((got["platform"], got["record"]), (None, False), url)


if __name__ == "__main__":
    unittest.main()
