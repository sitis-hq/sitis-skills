"""`cmr.py exposure`: one answer to "is this release out", for every step.

Why these tests. Six checks asked the question six ways, and each took a missing record for "not out".
Records began after the first releases, so only a read of the platforms says a release is not out;
until both are read the answer is "not verified", which refuses an act instead of permitting it. Any
public video, any scheduled video and any listing on the distributor, whatever its state, is out. An
act that cannot be undone (a regeneration, an upscale, an upload, a submit, scheduling story Shorts)
needs a read made in the same run.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from release_media import exposure  # noqa: E402
from release_media.common import Refusal  # noqa: E402
from test_release_media import SPEC, RunCase  # noqa: E402

RUN = "2026-12-09T10:00:00.000Z"
LATER = "2026-12-09T10:05:00.000Z"
EARLIER = "2026-12-08T10:00:00.000Z"
YT_EMPTY = {"verified": True, "as_of": LATER}
DK_ABSENT = {"state": "absent", "as_of": LATER, "title_tokens": []}
QUEUE = {"source": "publications"}  # a part `scan publications` wrote


def ex(youtube=None, distrokid=None, publications=(), release=None, **kw) -> dict:
    scan = {k: v for k, v in (("youtube", youtube), ("distrokid", distrokid)) if v is not None}
    return exposure.compute(scan or None, list(publications), release, run_started=RUN, **kw)


def fact(vid, out="on_platform", fmt="long", role="full-16x9", state="verified") -> dict:
    """One publication of this release's set as youtube-records' `publications` reads it."""
    return {"id": f"p-{vid}", "role": role, "state": state, "out": out, "video_id": vid, "format": fmt,
            "title": "Night Bus"}



class Submit(unittest.TestCase):
    """A submit asks "is it on the distributor", which only the distributor answers (review 3, H1): a public
    video never stands in for it, and a song public on the channel and absent on the distributor is the
    owner's question, never a silent pass."""

    PUBLIC = [fact("aaaaaaaaaa1", out="public")]

    def test_a_public_video_with_the_distributor_unread_refuses_the_submit(self):
        with self.assertRaises(Refusal) as e:
            ex(YT_EMPTY, {"state": "not verified", "reason": "signed out", "as_of": LATER}, self.PUBLIC,
               fresh_for="submit")
        self.assertEqual(e.exception.code, "EXPOSURE_NOT_VERIFIED")

    def test_youtube_done_and_the_distributor_absent_is_put_to_the_owner(self):
        got = ex(YT_EMPTY, DK_ABSENT, self.PUBLIC, fresh_for="submit")
        self.assertEqual((got["out"], got["submit"]), (True, "ask"))

    def test_absent_everywhere_is_submitted(self):
        self.assertEqual(ex(YT_EMPTY, DK_ABSENT, fresh_for="submit")["submit"], "submit")

    def test_listed_in_any_state_is_already_released(self):
        got = ex(None, {"state": "in_review", "as_of": LATER, "release_date": "2027-01-15"}, fresh_for="submit")
        self.assertEqual(got["submit"], "listed")


class Upload(unittest.TestCase):
    """The upload's "already out" counts only this release's full video (the owner's rule): a song listed on
    the distributor, or with Shorts on the channel, still gets its full video uploaded."""

    def test_a_listed_song_without_its_full_video_is_uploaded(self):
        got = ex(YT_EMPTY, {"state": "live", "as_of": LATER, "release_date": "2026-11-01"}, fresh_for="upload")
        self.assertEqual((got["out"], got["upload"]), (True, "upload"))

    def test_shorts_alone_do_not_stop_the_full_videos_upload(self):
        short = fact("aaaaaaaaaa1", out="public", fmt="short", role="short-9x16")
        self.assertEqual(ex(YT_EMPTY, DK_ABSENT, [short], fresh_for="upload")["upload"], "upload")

    def test_a_full_video_public_or_scheduled_is_out(self):
        for item in (fact("aaaaaaaaaa1", out="public"), fact("aaaaaaaaaa2", out="scheduled", state="handed_off")):
            self.assertEqual(ex(YT_EMPTY, DK_ABSENT, [item], fresh_for="upload")["upload"], "full-out")

    # A short song's full video runs under YouTube's 180-second Short limit: an item of the set that took it
    # for a Short never hides the item that published it as the full video, which says long.
    def test_a_long_item_of_a_video_wins_over_a_short_item_of_it(self):
        items = [fact("aaaaaaaaaa1", out="public", fmt="short", role="short-9x16"), fact("aaaaaaaaaa1", out="public")]
        got = ex(YT_EMPTY, DK_ABSENT, items, fresh_for="upload")
        self.assertEqual((got["upload"], got["public"][0]["format"]), ("full-out", "long"))
        scheduled = [fact("aaaaaaaaaa1", out="scheduled", state="handed_off", fmt="short", role="short-9x16"),
                     fact("aaaaaaaaaa1", out="scheduled", state="handed_off")]
        got = ex(YT_EMPTY, DK_ABSENT, scheduled, fresh_for="upload")
        self.assertEqual((got["upload"], got["scheduled"][0]["format"]), ("full-out", "long"))

    def test_an_item_without_a_format_is_no_full_video(self):
        self.assertEqual(ex(YT_EMPTY, DK_ABSENT, [fact("aaaaaaaaaa1", out="public", fmt=None)],
                            fresh_for="upload")["upload"], "upload")


class Publications(unittest.TestCase):
    """What went out is the publications' (ADR-689): no `publish:` record is read.
    A handed-off item is scheduled, a published one public by the visibility it records, and an item the
    worker is acting on, or whose outcome is unknown, is never read as not out."""

    def test_a_full_video_out_in_the_publications_is_out_with_no_publish_record(self):
        got = ex(YT_EMPTY, DK_ABSENT, [fact("aaaaaaaaaa1", out="public")], fresh_for="upload")
        self.assertEqual((got["out"], got["upload"], [p["video_id"] for p in got["public"]]),
                         (True, "full-out", ["aaaaaaaaaa1"]))

    def test_a_handed_off_full_video_is_scheduled(self):
        got = ex(YT_EMPTY, DK_ABSENT, [fact("aaaaaaaaaa1", out="scheduled", state="handed_off")], fresh_for="upload")
        self.assertEqual((got["out"], [s["video_id"] for s in got["scheduled"]], got["upload"]),
                         (True, ["aaaaaaaaaa1"], "full-out"))

    def test_a_private_or_queued_item_is_not_out_on_its_own(self):
        for out in ("private", "unlisted", "queued", "closed"):
            self.assertIs(ex(YT_EMPTY, DK_ABSENT, [fact("aaaaaaaaaa1", out=out)])["out"], False, out)

    def test_an_item_in_flight_or_unknown_is_never_not_out(self):
        for out in ("in_flight", "unknown"):
            got = ex(YT_EMPTY, DK_ABSENT, [fact(None, out=out, state="acting")])
            self.assertEqual((got["out"], [u["role"] for u in got["uncertain"]]), ("not verified", ["full-16x9"]), out)
        listed = {"state": "live", "as_of": LATER, "title_tokens": [], "release_date": "2026-02-27"}
        self.assertIs(ex(YT_EMPTY, listed, [fact(None, out="in_flight", state="acting")])["out"], True)


class BoundTitle(unittest.TestCase):
    """With the title bound (review 3, H5, M6), a part read under another title is not verified, with or
    without a release record, the channel's part as the distributor's."""

    def test_parts_read_under_another_title_are_not_verified_without_a_record(self):
        yt = {**YT_EMPTY, "title_tokens": ["working", "title"]}
        dk = {**DK_ABSENT, "title_tokens": ["working", "title"]}
        got = ex(yt, dk, title="Night Bus")
        self.assertEqual((got["out"], got["verified"]["youtube"], got["verified"]["distrokid"]),
                         ("not verified", False, False))

    def test_a_channel_part_without_its_title_is_not_verified_once_the_title_is_bound(self):
        self.assertFalse(ex(YT_EMPTY, {**DK_ABSENT, "title_tokens": ["night", "bus"]},
                            title="Night Bus")["verified"]["youtube"])

    def test_parts_read_under_the_bound_title_are_verified(self):
        got = ex({**YT_EMPTY, "title_tokens": ["night", "bus"]}, {**DK_ABSENT, "title_tokens": ["night", "bus"]},
                 title="Night Bus")
        self.assertIs(got["out"], False)

class Queue(unittest.TestCase):
    """What went out is the publications' alone (the owner, 2026-12-24): a post the owner's link recorded,
    whose visibility nobody read, is out as the platform holds it, and a Reel counts like a Short."""

    def test_a_post_recorded_from_his_link_is_out(self):
        got = ex(YT_EMPTY, DK_ABSENT, [fact("aaaaaaaaaa1", out="on_platform")], fresh_for="upload")
        self.assertEqual((got["out"], got["upload"], got["public"][0]["status"]), (True, "full-out", "on_platform"))

    def test_a_reel_is_out_and_leaves_the_full_video_to_upload(self):
        reel = {**fact("r1", out="public", fmt="short", role="short-9x16"), "platform": "instagram"}
        got = ex(YT_EMPTY, DK_ABSENT, [reel], fresh_for="upload")
        self.assertEqual((got["out"], got["upload"], got["public"][0]["platform"]), (True, "upload", "instagram"))

    def test_a_private_item_is_not_out(self):
        self.assertIs(ex(YT_EMPTY, DK_ABSENT, [fact("aaaaaaaaaa1", out="private")])["out"], False)


class NoChannelLists(unittest.TestCase):
    """No step reads the channel (the owner, 2026-12-24; ADR-897, ADR-1099): the `public` and `scheduled` lists
    an older `scan youtube` kept in the part were its matcher's guesses, and a guess is no fact of what is out.
    Only the set's publications count."""

    LONG = {"video_id": "aaaaaaaaaa1", "format": "long", "published_at": EARLIER}

    def test_a_parts_own_public_or_scheduled_list_counts_nothing(self):
        for lists in ({"public": [self.LONG]}, {"scheduled": [{**self.LONG, "publish_at": "2027-01-15T15:00:00Z"}]}):
            got = ex({**YT_EMPTY, **QUEUE, **lists}, DK_ABSENT, fresh_for="upload")
            self.assertEqual((got["out"], got["public"], got["scheduled"], got["upload"]),
                             (False, [], [], "upload"), lists)

    def test_an_older_channel_parts_list_names_nothing_out(self):
        got = ex({**YT_EMPTY, "public": [self.LONG]}, DK_ABSENT)
        self.assertEqual((got["out"], got["public"]), (False, []))


class Rules(unittest.TestCase):
    def test_nothing_read_is_not_verified_never_not_out(self):
        got = ex()
        self.assertEqual((got["out"], got["verified"]["youtube"], got["verified"]["distrokid"]),
                         ("not verified", False, False))
        self.assertEqual(got["distrokid"], {"state": "not verified"})

    def test_both_parts_read_and_empty_is_the_only_not_out(self):
        self.assertIs(ex(YT_EMPTY, DK_ABSENT)["out"], False)
        self.assertEqual(ex(YT_EMPTY)["out"], "not verified")
        self.assertEqual(ex(None, DK_ABSENT)["out"], "not verified")
        self.assertEqual(ex(YT_EMPTY, {"state": "not verified", "reason": "signed out", "as_of": LATER})["out"],
                         "not verified")

    def test_a_public_video_is_out(self):
        got = ex(YT_EMPTY, None, [fact("aaaaaaaaaa1", out="public")])
        self.assertEqual((got["out"], got["public"][0]["video_id"]), (True, "aaaaaaaaaa1"))

    def test_a_scheduled_video_is_out(self):
        got = ex(YT_EMPTY, DK_ABSENT, [fact("aaaaaaaaaa2", out="scheduled", state="handed_off")])
        self.assertEqual((got["out"], got["scheduled"][0]["video_id"]), (True, "aaaaaaaaaa2"))

    def test_any_listing_on_the_distributor_is_out_whatever_its_state(self):
        for state in ("live", "scheduled", "in_review", "processing", "needs_fix", "rejected", "taken_down",
                      "unknown"):
            got = ex(None, {"state": state, "as_of": LATER, "albumuuid": "A1A1A1A1", "release_date": "2026-02-27"})
            self.assertEqual((got["out"], got["distrokid"]["state"]), (True, state), state)

    def test_a_publication_out_is_a_fact_even_without_the_channels_part(self):
        got = ex(publications=[fact("aaaaaaaaaa3", out="public", fmt="short", role="short-9x16")])
        self.assertEqual((got["out"], [p["video_id"] for p in got["public"]]), (True, ["aaaaaaaaaa3"]))
        got = ex(release={"spec": SPEC, "status": "committed", "date": "2026-02-27", "distributor_state": "live",
                          "albumuuid": "A1A1A1A1"})
        self.assertIs(got["out"], True)


class Freshness(unittest.TestCase):
    def test_an_act_needs_the_parts_it_depends_on_read_in_this_run(self):
        stale_yt = {**YT_EMPTY, "as_of": EARLIER}
        for act, yt, dk in (("regenerate", stale_yt, DK_ABSENT), ("upscale", YT_EMPTY, {**DK_ABSENT, "as_of": EARLIER}),
                            ("upload", stale_yt, DK_ABSENT), ("story-shorts", stale_yt, DK_ABSENT),
                            ("submit", YT_EMPTY, {**DK_ABSENT, "as_of": EARLIER})):
            with self.assertRaises(Refusal, msg=act) as e:
                ex(yt, dk, fresh_for=act)
            self.assertEqual(e.exception.code, "SCAN_STALE", act)
        self.assertIs(ex(YT_EMPTY, DK_ABSENT, fresh_for="regenerate")["out"], False)
        # A submit depends on the distributor only.
        self.assertEqual(ex(stale_yt, DK_ABSENT, fresh_for="submit")["distrokid"]["state"], "absent")

    def test_not_verified_refuses_an_act(self):
        with self.assertRaises(Refusal) as e:
            ex(YT_EMPTY, None, fresh_for="regenerate")
        self.assertEqual(e.exception.code, "EXPOSURE_NOT_VERIFIED")
        self.assertIn("Create cover images", str(e.exception))

    def test_an_upload_or_story_shorts_need_the_channel_read_in_this_run_even_when_the_distributor_is_live(self):
        # DistroKid saying "live" makes the release out, but the upload's and the Shorts' own question is
        # what is on the channel: without that read an existing video is uploaded again.
        live = {"state": "live", "as_of": LATER, "title_tokens": [], "release_date": "2026-02-27"}
        for act in ("upload", "story-shorts"):
            with self.assertRaises(Refusal, msg=act) as e:
                ex(None, live, fresh_for=act)
            self.assertEqual(e.exception.code, "EXPOSURE_NOT_VERIFIED", act)
            with self.assertRaises(Refusal, msg=act) as e:
                ex({**YT_EMPTY, "as_of": EARLIER}, live, fresh_for=act)
            self.assertEqual(e.exception.code, "SCAN_STALE", act)
            self.assertIs(ex(YT_EMPTY, live, fresh_for=act)["out"], True)
        # A cover act on a live release is refused for being out, which needs no channel read.
        self.assertIs(ex(None, live, fresh_for="regenerate")["out"], True)

    def test_an_unknown_act_is_refused(self):
        with self.assertRaises(Refusal):
            ex(YT_EMPTY, DK_ABSENT, fresh_for="sing")


class Command(RunCase):
    def test_the_command_answers_from_the_records(self):
        r = self.run_()
        code, out = r.cmr("exposure")
        self.assertEqual((code, out["out"]), (0, "not verified"))
        # A publish record is no longer read: only the publications the scan read with the channel count.
        r.put("publish:aaaaaaaaaa5", {"video_id": "aaaaaaaaaa5", "release": SPEC, "format": "long",
                                      "published_at": EARLIER, "title": "Night Bus", "source": "x"})
        # A part an older scan wrote from the channel's uploads, with or without the publications, is no read
        # of the queue: what went out is the publications' as `scan publications` read them.
        bound = {"title_tokens": ["night", "bus"]}
        # Nor does what its matcher found public count as out: a title and a length only guessed the song.
        guessed = {"public": [{"video_id": "aaaaaaaaaa5", "format": "long", "published_at": EARLIER}]}
        for channel_part in (YT_EMPTY, {**YT_EMPTY, "publications": [], **bound},
                             {**YT_EMPTY, "publications": [], **bound, **guessed}):
            r.put(f"publish-scan:{SPEC}", {"v": 1, "youtube": channel_part, "distrokid": {**DK_ABSENT, **bound},
                                           "generation": 1})
            code, out = r.cmr("exposure")
            self.assertEqual((code, out["out"], out["verified"]["youtube"], out["public"]),
                             (0, "not verified", False, []), out)
        r.put(f"publish-scan:{SPEC}", {"v": 1, "youtube": {**YT_EMPTY, "publications": [], **bound, **QUEUE},
                                       "distrokid": {**DK_ABSENT, **bound}, "generation": 1})
        code, out = r.cmr("exposure")
        self.assertEqual((code, out["out"]), (0, False), out)
        r.put(f"publish-scan:{SPEC}", {"v": 1, "youtube": {**YT_EMPTY, **QUEUE, "publications": [
            fact("aaaaaaaaaa4", out="public")]}, "distrokid": DK_ABSENT, "generation": 1})
        code, out = r.cmr("exposure")
        self.assertEqual((code, out["out"], [p["video_id"] for p in out["public"]]), (0, True, ["aaaaaaaaaa4"]))

    def test_fresh_for_refuses_a_read_older_than_the_run(self):
        r = self.run_()
        bound = {"title_tokens": ["night", "bus"]}  # read under the release's title, long ago
        r.put(f"publish-scan:{SPEC}", {"v": 1, "youtube": {**YT_EMPTY, "as_of": EARLIER, "publications": [], **bound,
                                                   **QUEUE},
                                       "distrokid": {**DK_ABSENT, "as_of": EARLIER, **bound}, "generation": 1})
        code, out = r.cmr("exposure", "--fresh-for", "upload")
        self.assertEqual((code, out["code"]), (2, "SCAN_STALE"))


class TitleBound(unittest.TestCase):
    def test_absent_under_another_title_is_no_read_and_a_listing_under_it_stays_out(self):
        release = {"title": "Night Bus"}
        got = ex(YT_EMPTY, {**DK_ABSENT, "title_tokens": ["working", "title"]}, release=release)
        self.assertEqual((got["out"], got["verified"]["distrokid"]), ("not verified", False))
        got = ex(YT_EMPTY, {"state": "absent", "as_of": LATER}, release=release)  # no title said: unread
        self.assertEqual(got["out"], "not verified")
        got = ex(YT_EMPTY, {"state": "live", "as_of": LATER, "title_tokens": ["working", "title"],
                            "albumuuid": "A1A1A1A1", "release_date": "2026-02-27"}, release=release)
        self.assertIs(got["out"], True)
        self.assertIs(ex(YT_EMPTY, {**DK_ABSENT, "title_tokens": ["night", "bus"]}, release=release)["out"], False)


class TimestampForms(unittest.TestCase):
    """A chat's time may carry microseconds and +00:00, the tool's milliseconds and Z: the instant decides."""

    def test_a_read_a_microsecond_before_the_run_is_stale_whatever_its_form(self):
        answer = exposure.compute({"youtube": {**YT_EMPTY, "as_of": "2026-12-09T10:00:00.500Z"},
                                   "distrokid": {**DK_ABSENT, "as_of": "2026-12-09T10:00:00.500Z",
                                                 "title_tokens": ["night", "bus"]}},
                                  [], {"title": "Night Bus"}, run_started="2026-12-09T10:00:00.500001+00:00")
        with self.assertRaises(Refusal) as got:
            exposure.check_fresh(answer, "upload", "2026-12-09T10:00:00.500001+00:00")
        self.assertEqual(got.exception.code, "SCAN_STALE")

    def test_a_press_a_microsecond_after_the_offer_counts(self):
        from release_media import chat
        offer = {"id": "ab12", "offered_at": "2026-12-09T10:00:00.500Z",
                 "choices": [{"label": "Yes · ab12", "action": "yes", "subject": "*"}]}
        got = chat.first_presses(offer, [{"text": "Yes · ab12", "at": "2026-12-09T10:00:00.500001+00:00"}])
        self.assertEqual(got["answers"]["*"]["action"], "yes")


if __name__ == "__main__":
    unittest.main()
