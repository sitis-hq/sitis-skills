"""`cmr.py scan`: what is already out, read from the channel and the distributor, and "Ensure the release".

Why these tests. A release made before the records was public on the channel and released through the
distributor with no record of either, and two readings in a row concluded "not out" from the missing
records. The scan reads the platforms and records what they say; whatever it cannot decide (several
full videos, an unknown Short, two distributor entries) goes to the owner, and only a press found in
the chat answers it. One scanner runs per release, and each part is written on the version it read.
The release date is the distributor's: it overwrites a held or committed date and the old one goes to
`moves`; no date is proposed while the distributor is unread.
"""

from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_distrokid import A1, A2, A3, ARTIST, COLLAPSED, DELIVERED, EDIT, LIVE_CLASS, page, release, row  # noqa: E402
from test_release_media import FIX, MIX, REFRESH, RUN_ID, SPEC, Run, RunCase  # noqa: E402

PROFILE_TEMPLATE = "55555555-5555-4555-8555-555555555555"
CHANNEL = "UC" + "b" * 22
RECORDS_PY = str(FIX / "youtube-records" / "scripts" / "records.py")  # the matcher's stand-in
OTHER_SPEC = "66666666-0000-4000-8000-000000000066"
SCAN_KEY = f"publish-scan:{SPEC}"
EARLIER = "2026-02-27T15:00:00Z"
CHAT = "22222222-2222-4222-8222-222222222222"  # this step's chat (current-task.md)
OTHER_CHAT = "22222222-2222-4222-8222-000000000077"  # another step's chat
OTHER_RUN = "77777777-7777-4777-8777-777777777777"


def cand(vid: str, cls: str = "full", status: str = "public", *, recorded: str | None = None, story: bool = False,
         seconds: float = 199, publish_at: str | None = None, title: str = "Night Bus", fmt: str | None = None,
         fmt_from: str | None = None, held: str | None = None) -> dict:
    """A candidate as youtube-records' matcher gives it; its format is measured against the 200 s song
    unless a test gives the one this release's set holds it as. `held`: the role of the item of this
    release's set that names it (imported or scanned, so its visibility is the channel's); `recorded`: the
    mix record that gives it to this release."""
    if fmt is None:
        fmt, fmt_from = ("long" if seconds > 180 or seconds >= 160 else "short"), "length"
    return {"video_id": vid, "title": title, "duration_s": seconds, "class": cls, "status": status,
            "published_at": EARLIER, "publish_at": publish_at, "story": story, "recorded": recorded,
            "format": fmt, "format_from": fmt_from or ("publication" if held or recorded else "length"),
            "publication": None if held is None else {"id": f"p-{vid}", "set_key": f"release:{SPEC}", "role": held,
                                                      "state": "verified", "out": "on_platform"}}


YOUTUBE_DESTINATION = "d0d0d0d0-0000-4000-8000-00000000000a"  # the fake list-destinations' YouTube


def pub(vid: str | None, role: str = "full-16x9", state: str = "published", *, visibility: str | None = "public",
        set_key: str = f"release:{SPEC}", fmt: str | None = None) -> dict:
    """One item of a `list-publications` answer, as the worker gives it; `vid` is its platform id once out."""
    return {"id": f"p-{role}-{vid}", "setKey": set_key, "destinationId": YOUTUBE_DESTINATION, "role": role,
            "state": state, "fromThisStep": False, "follows": None,
            "source": {"idea": None, "plan": None, "format": fmt},
            "metadata": {"title": "Night Bus"} if visibility else None, "links": [], "timing": None,
            "timeBinding": None, "assetRefs": None, "review": None, "needsOwner": None,
            "platformRef": {"id": vid, "url": f"https://youtu.be/{vid}"} if vid else None,
            "visibility": visibility, "cancelReason": None, "proposedAt": EARLIER}


class ScanRun(Run):
    """A run of a step that holds both platforms, with the channel's profile and the release record."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.setting("MUSIC_PERFORMER_NAME", ARTIST, locked=False)
        self.setting("YOUTUBE_PUBLISH_TIME", "10:00", locked=False)
        self.save("foreign-records.json", {PROFILE_TEMPLATE: {"profile:channel": {
            "key": "profile:channel", "data": {"channel_id": CHANNEL, "timezone": "America/New_York"}}}})
        self.put(f"asset:{SPEC}:audio-final-1", {
            "v": 1, "role": "audio-final-1", "origin": "generated", "state": "approved", "s3_key": "k", "sha256": "s",
            "bytes": 1, "duration_s": 200.0, "model": "m", "provider_task_id": "t", "provider_cli": "c",
            "policy": {"key": "AI_MUSIC_MODEL_POLICY", "text": "generate music V6", "model": "m"},
            "approved_at": "2026-12-01"})

    def youtube_files(self, candidates: list[dict], *, channel: str = CHANNEL, uploads: int = 3,
                      truncated: bool | None = False, videos: list[dict] | None = None,
                      extra_videos: list[dict] | None = None, excluded: list[dict] | None = None,
                      repeat: int = 0, stated: int | str | None = "items", private: int = 0,
                      also: tuple[str, ...] = (), required: dict | None = None,
                      publications: list[dict] | None = None) -> list[str]:
        """The channel's two files, the run's `list-publications` answer, and what the matcher finds in them
        (its stand-in answers `match.json`, giving a candidate to the set whose item names its id)."""
        items = [{"video_id": c["video_id"], "published_at": EARLIER} for c in candidates] + \
            [{"video_id": f"x{n:010d}", "published_at": EARLIER} for n in range(uploads)] + \
            [{"video_id": v["video_id"], "published_at": v["published_at"]} for v in extra_videos or []] + \
            [{"video_id": i, "published_at": EARLIER} for i in also]
        if videos is None:
            videos = [{"video_id": i["video_id"], "title": "Something else", "privacy": "public",
                       "published_at": i["published_at"], "duration_s": 100} for i in items]
            by_id = {v["video_id"]: v for v in extra_videos or []}
            videos = [by_id.get(v["video_id"], v) for v in videos]
            for v in videos[len(videos) - private:] if private else []:
                v["privacy"] = "private"
        public = sum(1 for v in videos if v.get("privacy") == "public")
        items = items + items[:repeat]  # a pass that listed a video twice
        doc = {"ok": True, "channel_id": channel, "items": items, "videos": videos, "max": 5000,
               **({"required": required} if required else {})}
        if truncated is not None:
            doc["truncated"] = truncated
        row = {"channel_id": channel}
        if stated is not None:
            row["videos"] = public if stated == "items" else stated
        (self.dir / "channels.json").write_text(json.dumps({"ok": True, "channels": [row]}))
        (self.dir / "uploads.json").write_text(json.dumps(doc))
        (self.dir / "publications.json").write_text(json.dumps(
            {"success": True, "command": "list-publications", "data": {"publications": publications or []}}))
        self.save("match.json", {"candidates": candidates, "excluded": excluded or []})
        return ["--profile-template-id", PROFILE_TEMPLATE, "--channels-file", "channels.json",
                "--uploads-file", "uploads.json", "--publications-file", "publications.json",
                "--records-py", RECORDS_PY]

    def match_calls(self) -> list[dict]:
        return self.load_lines("match-calls.jsonl")

    def distrokid_files(self, pages: list[dict], release_page: dict | None = None) -> list[str]:
        args = []
        for n, p in enumerate(pages):
            (self.dir / f"list-{n}.json").write_text(json.dumps(p))
            args += ["--list-file", f"list-{n}.json"]
        if release_page is not None:
            (self.dir / "release.json").write_text(json.dumps(release_page))
            args += ["--release-file", "release.json"]
        return args

    def held(self, date: str = "2027-01-15", status: str = "held") -> None:
        self.put(f"release:{SPEC}", {"v": 1, "spec": SPEC, "date": date, "time": "10:00", "title": "Night Bus",
                                     "pitch_ok": False, "status": status, "held_at": "2026-11-01T00:00:00Z",
                                     "source": "Create Music Release"})


class ScanCase(RunCase):
    def scan_run(self, **kw) -> ScanRun:
        r = ScanRun(**kw)
        self.addCleanup(r.close)
        r.held()
        return r

    def begun(self, **kw) -> ScanRun:
        r = self.scan_run(**kw)
        code, out = r.cmr("scan", "begin")
        self.assertEqual((code, out["scan"]), (0, "claimed"), out)
        return r


class Claim(ScanCase):
    def test_one_scanner_claims_the_release_and_ends_by_committing(self):
        r = self.begun()
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "claimed")
        self.assertEqual(r.records()[SCAN_KEY]["generation"], 1)
        code, out = r.cmr("scan", "end")
        self.assertEqual(code, 0, out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "committed")

    def test_a_second_scanner_waits_for_the_first_and_reads_its_result(self):
        r = self.scan_run()
        r.save("intents.json", {f"scan:{SPEC}:1": {"status": "claimed", "claimingTaskId": "another-step"}})
        r.save("intent-flips.json", {f"scan:{SPEC}:1": 2})
        code, out = r.cmr("scan", "begin", "--wait", "30", "--poll", "0")
        self.assertEqual((code, out["scan"]), (0, "done-by-another"), out)
        self.assertIn("exposure", out)

    def test_another_steps_scan_names_the_parts_this_step_still_has_to_read(self):
        # The other scanner was "Create text content", which reads only DistroKid: the cover step must
        # not skip the channel's part on its account.
        r = self.scan_run(title="Create cover images")
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "distrokid": {
            "state": "absent", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["night", "bus"]}})
        r.save("intents.json", {f"scan:{SPEC}:2": {"status": "claimed", "claimingTaskId": "another-step"}})
        r.save("intent-flips.json", {f"scan:{SPEC}:2": 1})
        code, out = r.cmr("scan", "begin", "--wait", "30", "--poll", "0")
        self.assertEqual((code, out["scan"]), (0, "done-by-another"), out)
        self.assertEqual(out["parts_missing"], ["youtube"])

    def test_a_live_claim_on_the_record_is_waited_for_never_taken_over(self):
        # The first scanner claimed generation 1 and wrote it; the second must wait on that claim, not
        # claim generation 2 over it.
        r = self.begun()
        rec = r.records()[SCAN_KEY]
        first = {**rec["claim"], "run_id": OTHER_RUN, "chat_id": OTHER_CHAT}  # another step's run
        r.put(SCAN_KEY, {**rec, "claim": first})
        r.save("intents.json", {f"scan:{SPEC}:1": {"status": "claimed", "claimingTaskActive": True}})
        r.save("intent-flips.json", {f"scan:{SPEC}:1": 2})
        code, out = r.cmr("scan", "begin", "--wait", "30", "--poll", "0")
        self.assertEqual((code, out["scan"]), (0, "done-by-another"), out)
        self.assertEqual(r.records()[SCAN_KEY]["claim"], first)
        self.assertNotIn(f"scan:{SPEC}:2", r.load("intents.json", {}))

    def test_a_live_claim_that_does_not_end_in_the_wait_is_refused(self):
        r = self.begun()
        rec = r.records()[SCAN_KEY]
        r.put(SCAN_KEY, {**rec, "claim": {**rec["claim"], "run_id": OTHER_RUN, "chat_id": OTHER_CHAT}})
        r.save("intents.json", {f"scan:{SPEC}:1": {"status": "claimed", "claimingTaskActive": True}})
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["code"]), (2, "SCAN_IN_FLIGHT"), out)

    # A claim never expires on the platform and an intent in flight is never retried, so a scanner whose
    # run ended without `scan end` locked its release for good (review 3, C1).
    def stale(self, *, chat: str = OTHER_CHAT, active: bool | None = False, claimed_at: str | None = None) -> ScanRun:
        r = self.begun()
        rec = r.records()[SCAN_KEY]
        claim = {**rec["claim"], "run_id": OTHER_RUN, "chat_id": chat}
        if claimed_at:
            claim["claimed_at"] = claimed_at
        r.put(SCAN_KEY, {**rec, "claim": claim})
        r.save("intents.json", {f"scan:{SPEC}:1": {"status": "claimed", "claimingTaskId": "other",
                                                    **({} if active is None else {"claimingTaskActive": active})}})
        return r

    def test_a_claim_whose_step_has_no_active_run_is_failed_and_taken_over(self):
        r = self.stale()
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["scan"], out["generation"]), (0, "claimed", 2), out)
        intents = r.load("intents.json", {})
        self.assertEqual(intents[f"scan:{SPEC}:1"]["status"], "failed")
        self.assertEqual(r.records()[SCAN_KEY]["claim"]["run_id"], RUN_ID)

    def test_a_retry_of_the_same_step_takes_over_its_earlier_runs_claim(self):
        # The same chat is the same step; its earlier run has ended, since this one runs.
        r = self.stale(chat=CHAT, active=True)
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["scan"], out["generation"]), (0, "claimed", 2), out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "failed")

    def test_a_claim_whose_lease_lapsed_is_taken_over_without_settling_the_live_steps_intent(self):
        r = self.stale(active=True, claimed_at="2026-01-01T00:00:00.000Z")
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["scan"], out["generation"]), (0, "claimed", 2), out)
        # The platform lets only that live step settle its claim: it is left as it is.
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "claimed")

    def test_a_crashed_run_whose_activity_is_unknown_is_waited_on_until_its_lease_lapses(self):
        r = self.stale(active=None)
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["code"]), (2, "SCAN_IN_FLIGHT"), out)

    # The next generation claimed, then its record write failed: the claim named nowhere locked the
    # release for good, since a later scan waited on it without the takeover rules (review 4, H2).
    def test_a_failed_record_write_after_the_claim_fails_the_claim(self):
        r = self.scan_run()
        r.save("upsert-fails.json", ["publish-scan:"])
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "failed")
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["scan"], out["generation"]), (0, "claimed", 1), out)

    def orphan(self, **status) -> ScanRun:
        """The record's claim is generation 1, ended; generation 2 is claimed but no record names it."""
        r = self.begun()
        self.assertEqual(r.cmr("scan", "end", "--failed", "stopped")[0], 0)
        r.save("intents.json", {**r.load("intents.json", {}),
                                f"scan:{SPEC}:2": {"status": "claimed", "claimingTaskId": "other", **status}})
        return r

    def test_an_orphaned_next_generation_whose_step_ended_is_taken_over(self):
        r = self.orphan(claimingTaskActive=False, updatedAt="2026-12-09T00:00:00Z")
        for _ in range(2):  # the reviewer's probe: refused once, and again on a second call
            code, out = r.cmr("scan", "begin", "--wait", "1", "--poll", "0")
            self.assertEqual((code, out.get("scan")), (0, "claimed"), out)
        # Failed, then claimed again as fresh by this run, which the record now names.
        claim = r.records()[SCAN_KEY]["claim"]
        self.assertEqual((claim["intent"], claim["run_id"]), (f"scan:{SPEC}:2", RUN_ID))

    def test_an_orphan_of_this_steps_earlier_run_is_taken_over(self):
        # The same step runs again (this run): its latest run ended after the orphan was claimed.
        r = self.orphan(claimingTaskActive=True, updatedAt="2026-12-09T00:00:00Z",
                        claimingTaskLastRunEndedAt="2026-12-09T00:05:00Z")
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out.get("scan")), (0, "claimed"), out)

    def test_an_orphan_past_its_lease_is_passed_over_for_the_next_generation(self):
        r = self.orphan(claimingTaskActive=True, updatedAt="2026-01-01T00:00:00Z")
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out.get("scan"), out.get("generation")), (0, "claimed", 3), out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:2"]["status"], "claimed")  # a live step's

    def test_a_live_next_generation_is_still_waited_on(self):
        r = self.orphan(claimingTaskActive=True, updatedAt=datetime.now(timezone.utc).isoformat())
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out.get("code")), (2, "SCAN_IN_FLIGHT"), out)

    def test_scan_end_failed_fails_the_claim_and_the_next_scan_begins_at_once(self):
        r = self.begun()
        code, out = r.cmr("scan", "end", "--failed", "the session lapsed")
        self.assertEqual((code, out["scan"]), (0, "failed"), out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "failed")
        self.assertEqual(r.cmr("scan", "end")[1]["scan"], "failed")  # ending it again changes nothing
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["scan"], out["generation"]), (0, "claimed", 2), out)

    def test_a_read_the_tool_refuses_ends_the_claim_so_the_release_is_never_locked(self):
        # The reviewed deadlock: an unconfirmed wording refuses the first read of every release.
        r = self.begun()
        r.save("wording-unconfirmed.json", True)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"), out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "failed")
        self.assertEqual(r.records()[SCAN_KEY]["claim"]["ended"], "failed")
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["scan"], out["generation"]), (0, "claimed", 2), out)

    def test_a_usage_error_keeps_the_claim(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid")
        self.assertEqual((code, out["code"]), (2, "USAGE"), out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "claimed")

    def test_a_distributor_part_read_under_another_title_is_missing(self):
        r = self.scan_run(title="Create text content")
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "distrokid": {
            "state": "absent", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["working", "title"]}})
        r.save("intents.json", {f"scan:{SPEC}:2": {"status": "claimed", "claimingTaskId": "another-step"}})
        r.save("intent-flips.json", {f"scan:{SPEC}:2": 1})
        code, out = r.cmr("scan", "begin", "--wait", "30", "--poll", "0")
        self.assertEqual((code, out["parts_missing"]), (0, ["distrokid"]), out)

    def test_a_channel_part_awaiting_the_owner_is_reported_with_its_offer_never_as_missing(self):
        r = self.scan_run(title="Create cover images")
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "youtube": {
            "verified": False, "as_of": "9999-01-01T00:00:00.000Z", "public": [], "scheduled": [], "private": [],
            "questions": {"offer": "ab12", "open": ["aaaaaaaaaa1"]}},
            "distrokid": {"state": "absent", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["night", "bus"]}})
        r.save("intents.json", {f"scan:{SPEC}:2": {"status": "claimed", "claimingTaskId": "another-step"}})
        r.save("intent-flips.json", {f"scan:{SPEC}:2": 1})
        code, out = r.cmr("scan", "begin", "--wait", "30", "--poll", "0")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["parts_missing"], out["awaiting_answers"]), ([], {"youtube": "ab12"}), out)

    def test_a_question_that_could_not_be_sent_leaves_the_older_one_open(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2")])
        _, first = r.cmr("scan", "youtube", *files)
        r.save("send-fails.json", 1)
        # An upload new since is asked (the ones the open question lists wait for its press).
        code, _ = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2"),
                                                             cand("aaaaaaaaaa3")]))
        self.assertNotEqual(code, 0)
        self.assertNotIn("superseded_at", r.records()[f"offer:{SPEC}:{first['offer']}"])

    def test_exposure_reads_no_publish_record(self):
        # The publications are what went out (ADR-689): 500 old `publish:` rows are not read at all.
        r = self.scan_run()
        for n in range(500):
            r.put(f"publish:v{n:010d}", {"video_id": f"v{n:010d}", "release": SPEC})
        code, out = r.cmr("exposure")
        self.assertEqual((code, out["out"]), (0, "not verified"), out)
        self.assertNotIn("publish:", [q[1] for q in r.load_lines("queries.jsonl")])

    def test_a_scan_still_in_flight_is_refused_after_the_wait(self):
        r = self.scan_run()
        r.save("intents.json", {f"scan:{SPEC}:1": {"status": "claimed", "claimingTaskId": "another-step"}})
        code, out = r.cmr("scan", "begin", "--wait", "0", "--poll", "0")
        self.assertEqual((code, out["code"]), (2, "SCAN_IN_FLIGHT"))

    def test_a_part_is_not_written_without_the_claim(self):
        r = self.scan_run()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([]))
        self.assertEqual((code, out["code"]), (2, "SCAN_NOT_CLAIMED"))
        self.assertNotIn("youtube", r.records().get(SCAN_KEY, {}))

    def test_a_lost_write_merges_the_other_part_and_never_loses_it(self):
        r = self.begun()
        other = {**r.records()[SCAN_KEY], "youtube": {"verified": True, "as_of": "2026-12-09T09:00:00Z",
                                                      "public": [], "scheduled": [], "private": []}}
        r.save("race.json", {SCAN_KEY: other})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)
        rec = r.records()[SCAN_KEY]
        self.assertEqual((rec["distrokid"]["state"], rec["youtube"]["verified"]), ("absent", True))


class YouTube(ScanCase):
    def test_a_token_of_another_channel_stops_and_records_nothing(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")], channel="UC" + "c" * 22))
        self.assertEqual((code, out["code"]), (2, "CHANNEL_MISMATCH"))
        self.assertNotIn("youtube", r.records()[SCAN_KEY])

    def test_a_list_cut_short_or_not_saying_whether_it_is_whole_is_refused(self):
        # The cut-off is the list's own, never a flag's default: a list made with data_api's default
        # --max, or with --since, says truncated, and one that does not say is not proof either.
        r = self.begun()
        for files in (r.youtube_files([], truncated=True), r.youtube_files([], truncated=None)):
            r.cmr("scan", "begin")  # a refused read ends the claim: each read is its own scan
            code, out = r.cmr("scan", "youtube", *files)
            self.assertEqual((code, out["code"], out["scan"]), (2, "UPLOADS_TRUNCATED", "failed"), out)
        self.assertNotIn("youtube", r.records()[SCAN_KEY])

    def test_every_truncated_refusal_says_to_list_the_owners_uploads_with_mine(self):
        # Only `uploads --mine` runs the owner's search, the second source a short playlist needs: advice
        # without it would loop on the same refusal (review 6, R6-4).
        r = self.begun()
        for files in (r.youtube_files([], truncated=True), r.youtube_files([cand("aaaaaaaaaa1")], repeat=1),
                      r.youtube_files([cand("aaaaaaaaaa1")], uploads=3, stated=5)):
            r.cmr("scan", "begin")
            code, out = r.cmr("scan", "youtube", *files)
            self.assertEqual((code, out["code"]), (2, "UPLOADS_TRUNCATED"), out)
            self.assertIn("uploads --mine --max 5000 --with-stats", out["error"])
        skill = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text()
        self.assertNotIn("`uploads --max 5000", skill)

    def test_a_list_that_repeats_a_video_is_refused_though_it_says_it_is_whole(self):
        # YouTube's uploads playlist can reorder between two page requests: a list holding a video twice
        # skipped another, whatever its truncated says, and a set comparison cannot see it.
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")], repeat=1))
        self.assertEqual((code, out["code"]), (2, "UPLOADS_TRUNCATED"), out)
        self.assertIn("aaaaaaaaaa1", out["error"])
        self.assertNotIn("youtube", r.records()[SCAN_KEY])

    def test_a_list_with_fewer_videos_than_the_channel_states_is_refused(self):
        # The channel's videoCount counts its public videos, so a whole list holds at least that many;
        # one with fewer lost a video, as the dry scan's lists did, each one short of its channel.
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1")], uploads=3, stated=5)
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual((code, out["code"]), (2, "UPLOADS_TRUNCATED"), out)
        self.assertIn("5", out["error"])
        for stated in (None, "many"):
            r.cmr("scan", "begin")
            code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")], stated=stated))
            self.assertEqual((code, out["code"]), (2, "UPLOADS_TRUNCATED"), out)  # no count, no proof

    def test_the_channels_count_bounds_the_lists_public_rows_not_all_of_them(self):
        # videoCount counts public videos only; a list padded by scheduled or private uploads could miss
        # as many public ones and still reach the count, so only its public rows are compared.
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")], uploads=3, private=2, stated=4))
        self.assertEqual((code, out["code"]), (2, "UPLOADS_TRUNCATED"), out)
        self.assertIn("2 public", out["error"])

    def test_a_status_row_given_twice_counts_once_against_the_channels_count(self):
        # A list made before its ids were made unique carried one status row per item, a repeated video's
        # twice: counting rows would let that repeat stand in for the video it pushed off the list.
        r = self.begun()
        items = [{"video_id": f"x{n:010d}", "title": "Something else", "privacy": "public",
                  "published_at": EARLIER, "duration_s": 100} for n in range(3)]
        code, out = r.cmr("scan", "youtube", *r.youtube_files([], uploads=3, videos=items + items[:1], stated=4))
        self.assertEqual((code, out["code"]), (2, "UPLOADS_TRUNCATED"), out)
        self.assertIn("3 public", out["error"])

    def test_a_video_the_records_name_that_the_list_lacks_is_asked_by_id_first(self):
        # The count cannot see scheduled and private uploads, nor a skipped public one while the count lags;
        # the recipe's own videos are known from its records, so each must be in the list.
        r = self.begun()
        r.put("publish:rrrrrrrrrr1", {"video_id": "rrrrrrrrrr1", "release": SPEC})
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual((code, out["code"]), (2, "UPLOADS_RECORDED_MISSING"), out)
        self.assertIn("--require-ids rrrrrrrrrr1", out["error"])
        self.assertNotIn("youtube", r.records()[SCAN_KEY])
        r.cmr("scan", "begin")
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")], also=("rrrrrrrrrr1",)))
        self.assertEqual(code, 0, out)

    def test_an_old_records_video_youtube_no_longer_has_asks_nothing(self):
        # An old `publish:` record decides nothing (youtube-records' rule 4): its video is asked for by id,
        # so a short list is caught, and one YouTube no longer has is no question of any release.
        r = self.begun()
        r.put("publish:rrrrrrrrrr1", {"video_id": "rrrrrrrrrr1", "release": SPEC})
        r.put("publish:rrrrrrrrrr2", {"video_id": "rrrrrrrrrr2", "release": OTHER_SPEC})
        files = r.youtube_files([cand("aaaaaaaaaa1")], required={"asked": ["rrrrrrrrrr1", "rrrrrrrrrr2"], "added": [],
                                                                 "other_channel": ["rrrrrrrrrr2"], "gone": ["rrrrrrrrrr1"]})
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual(code, 0, out)
        self.assertNotIn("recorded_gone", r.records()[SCAN_KEY]["youtube"])

    def test_a_video_this_releases_set_holds_that_youtube_no_longer_has_is_asked_about_this_release(self):
        for where in ("gone", "other_channel"):
            r = self.begun()
            required = {"asked": ["rrrrrrrrrr1"], "added": [], "other_channel": [], "gone": []}
            required[where] = ["rrrrrrrrrr1"]
            files = r.youtube_files([cand("aaaaaaaaaa1")], required=required, publications=[pub("rrrrrrrrrr1")])
            code, out = r.cmr("scan", "youtube", *files)
            self.assertEqual(code, 0, out)
            part = r.records()[SCAN_KEY]["youtube"]
            self.assertEqual((part["verified"], part["recorded_gone"]), (False, ["rrrrrrrrrr1"]), where)
            self.assertIn("rrrrrrrrrr1", part["questions"]["open"])
            choice = next(c for c in out["choices"] if c["action"] == "video-gone")
            self.assertEqual(choice["subject"], "rrrrrrrrrr1")
            r.replies(choice["label"])
            code, out = r.cmr("scan", "youtube", *files, "--answers", out["offer"])
            self.assertEqual(code, 0, out)
            part = r.records()[SCAN_KEY]["youtube"]
            self.assertEqual((part["verified"], "recorded_gone" in part), (True, False), where)

    def test_uploads_without_a_row_for_every_item_are_refused(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")], videos=[]))
        self.assertEqual((code, out["code"]), (2, "UPLOADS_TRUNCATED"), out)

    def test_the_scan_runs_the_matcher_itself_on_the_releases_own_title_length_and_records(self):
        # Nothing the agent assembles is an input: the title is the release's, the length the approved
        # audio's, and the records file is built by the tool from this recipe's and the Mix recipe's memory.
        r = self.begun()
        r.put(f"publish:{OTHER_SPEC}:a", {"video_id": "zzzzzzzzzz1", "release": OTHER_SPEC})
        r.save("foreign-records.json", {**r.load("foreign-records.json", {}), MIX: {
            "mix:1": {"key": "mix:1", "data": {"video_id": "zzzzzzzzzz2"}}}})
        r.set_mix_records(1)
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")], also=("zzzzzzzzzz1",)))
        self.assertEqual(code, 0, out)
        call = r.match_calls()[-1]
        flags = dict(zip(call["argv"][1::2], call["argv"][2::2]))
        self.assertEqual((flags["--title"], flags["--audio-seconds"], flags["--release"], flags["--performer"]),
                         ("Night Bus", "200.0", SPEC, ARTIST))
        self.assertIn(f"publish:{OTHER_SPEC}:a", call["records"])
        self.assertIn("mix:1", call["records"])

    def test_a_match_file_from_the_agent_is_no_input(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([]), "--match-file", "match.json")
        self.assertNotEqual(code, 0)

    def test_a_records_read_that_may_be_cut_is_refused(self):
        # query-template-records stops at its limit and says nothing: a full page may be a cut one.
        r = self.begun()
        for n in range(500):
            r.put(f"publish:{OTHER_SPEC}:{n:04d}", {"video_id": f"v{n:010d}", "release": OTHER_SPEC})
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual((code, out["code"]), (2, "RECORDS_CUT"), out)
        self.assertNotIn("youtube", r.records()[SCAN_KEY])

    def test_the_recipes_own_scan_claims_never_reach_the_read_limit(self):
        # Every scan adds a claim:scan: record the platform keeps for good; only an upload's claim can
        # name a video, so only those are read (review 3, H4).
        r = self.begun()
        for n in range(500):
            r.put(f"claim:scan:{SPEC}:{n}", {"status": "committed"})
        r.put(f"claim:upload:youtube:{OTHER_SPEC}:full-16x9", {"status": "committed", "result": {"videoId": "v"}})
        code, out = r.cmr("scan", "youtube", *r.youtube_files([]))
        self.assertEqual(code, 0, out)
        sent = json.loads(next((r.dir / "work" / "release-media").glob("*match-records.json")).read_text())
        prefixes = [q[1] for q in r.load_lines("queries.jsonl")]
        self.assertIn("claim:upload:", prefixes)
        self.assertNotIn("claim:", prefixes)
        self.assertFalse(any(e["key"].startswith("claim:scan:") for e in sent))
        self.assertTrue(any(e["key"].startswith("claim:upload:") for e in sent))

    def test_fewer_mix_records_than_the_platform_states_is_refused(self):
        r = self.begun()
        r.set_mix_records(3)
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual((code, out["code"]), (2, "RECORDS_CUT"), out)

    def test_without_the_mix_recipe_declared_nothing_is_matched(self):
        r = self.begun()
        r.drop_reads()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual((code, out["code"]), (2, "MIX_READ_MISSING"), out)

    def test_a_matcher_that_is_not_youtube_records_is_refused(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1")])
        files[files.index("--records-py") + 1] = str(r.dir / "records.py")
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual((code, out["code"]), (2, "USAGE"), out)

    def test_a_song_sharing_its_title_with_another_release_has_every_video_asked(self):
        r = self.begun()
        r.put(f"release:{OTHER_SPEC}", {"v": 1, "spec": OTHER_SPEC, "date": "2025-05-02", "time": "10:00",
                                        "title": "Night Bus", "pitch_ok": False, "status": "committed",
                                        "held_at": "2025-04-01T00:00:00Z", "source": "Create Music Release"})
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["publication_records"], [])
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["questions"]["open"], ["aaaaaaaaaa1"])

    def test_exactly_one_public_full_video_is_out_at_once_and_recorded_on_the_owners_one_press(self):
        # Create Music Release's Requirement 16.4: the one public full-length video the queue does not hold is
        # put to the owner with one button; until he presses it, it counts as out and nothing is recorded.
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1")])
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["verified"], [p["video_id"] for p in part["public"]]), (True, ["aaaaaaaaaa1"]))
        self.assertEqual((out["publication_records"], part["confirm"]["open"]), ([], ["aaaaaaaaaa1"]))
        self.assertEqual([(c["action"], c["subject"]) for c in out["choices"]], [("is-song", "aaaaaaaaaa1")])
        self.assertEqual(r.cmr("exposure", "--fresh-for", "upload")[1]["upload"], "full-out")
        r.replies(out["choices"][0]["label"])
        code, out = r.cmr("scan", "youtube", *files, "--answers", out["offer"])
        self.assertEqual(code, 0, out)
        [argv] = out["publication_records"]
        flags = dict(zip(argv[0::2], argv[1::2]))
        self.assertEqual((flags["--platform-id"], flags["--format"], flags["--role"], flags["--set-key"]),
                         ("aaaaaaaaaa1", "long", "full-16x9", f"release:{SPEC}"))
        self.assertNotIn("confirm", r.records()[SCAN_KEY]["youtube"])

    def test_a_run_nobody_started_by_hand_asks_nothing_and_records_nothing(self):
        r = self.begun(who="schedule")
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual(code, 0, out)
        self.assertEqual((out["publication_records"], "offer" in out, r.messages()), ([], False, []))
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["confirm"]["open"], ["aaaaaaaaaa1"])

    def test_a_shape_like_an_old_release_puts_its_one_full_video_to_the_owner(self):
        # An unheld full video and two Shorts the set already holds: three public videos, one confirmation.
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([
            cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2", "short", seconds=40, held="short-9x16"),
            cand("aaaaaaaaaa3", "short", seconds=50, held="preview-9x16")]))
        self.assertEqual(code, 0, out)
        self.assertEqual([c["subject"] for c in out["choices"]], ["aaaaaaaaaa1"])
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["verified"], len(part["public"])), (True, 3))

    def test_a_second_public_full_video_beside_a_recorded_one_is_asked_never_written(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([
            cand("aaaaaaaaaa1", held="full-16x9"), cand("aaaaaaaaaa2")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["publication_records"], [])
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["questions"]["open"], ["aaaaaaaaaa2"])

    def test_an_upload_of_unknown_status_leaves_the_channel_not_verified(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1", status="unknown")]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertFalse(part["verified"])
        self.assertEqual([u["video_id"] for u in part["unknown"]], ["aaaaaaaaaa1"])

    def test_public_uploads_near_the_release_that_did_not_match_are_kept_for_the_owners_check(self):
        r = self.begun()
        near = {"video_id": "eeeeeeeeee1", "title": "Midnight Drive", "privacy": "public",
                "published_at": "2026-12-20T15:00:00Z", "duration_s": 199}
        far = {"video_id": "eeeeeeeeee2", "title": "Old Song", "privacy": "public",
               "published_at": "2025-01-01T15:00:00Z", "duration_s": 199}
        code, out = r.cmr("scan", "youtube", *r.youtube_files([], uploads=0, extra_videos=[near, far]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual([u["video_id"] for u in part["nearby_unmatched"]], ["eeeeeeeeee1"])

    def test_a_scheduled_video_is_recorded_scheduled_never_published(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([
            cand("aaaaaaaaaa1", status="scheduled", publish_at="2027-01-15T15:00:00Z")]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["public"], [s["video_id"] for s in part["scheduled"]]), ([], ["aaaaaaaaaa1"]))
        self.assertEqual(out["publication_records"], [])

    def test_a_private_or_unlisted_video_without_a_schedule_is_reported_only(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1", status="private"),
                                                              cand("aaaaaaaaaa2", status="unlisted")]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["verified"], part["public"], len(part["private"])), (True, [], 2))

    def test_several_full_videos_or_an_unknown_short_go_to_the_owner(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([
            cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2"), cand("aaaaaaaaaa3", "short", seconds=40)]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["verified"], sorted(part["questions"]["open"])),
                         (False, ["aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"]))
        labels = [b["label"] for b in r.messages()[-1]["buttons"]]
        self.assertTrue(any("None of these" in x for x in labels))
        self.assertTrue(all(x.endswith(" · " + out["offer"]) for x in labels))
        self.assertEqual(out["publication_records"], [])

    def test_none_of_these_settles_only_the_uploads_the_question_listed(self):
        # A scheduled full video and an upload of unread status were never in the question: the owner's
        # "None of these" says nothing of them, and nothing of an upload the next list adds.
        r = self.begun()
        listed = [cand("aaaaaaaaaa1", "ask")]
        others = [cand("ssssssssss1", status="scheduled", publish_at="2027-01-15T15:00:00Z"),
                  cand("uuuuuuuuuu1", status="unknown"), cand("pppppppppp1", status="private")]
        _, asked = r.cmr("scan", "youtube", *r.youtube_files(listed + others))
        self.assertEqual([c["subject"] for c in asked["choices"] if c["subject"] != "*"], ["aaaaaaaaaa1"] * 2)
        r.replies(next(c["label"] for c in asked["choices"] if c["action"] == "none-of-these"))
        new = cand("nnnnnnnnnn1", "ask")
        code, out = r.cmr("scan", "youtube", *r.youtube_files(listed + others + [new]), "--answers", asked["offer"])
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual([s["video_id"] for s in part["scheduled"]], ["ssssssssss1"])
        self.assertEqual([u["video_id"] for u in part["unknown"]], ["uuuuuuuuuu1"])
        self.assertEqual([u["video_id"] for u in part["private"]], ["pppppppppp1"])
        self.assertEqual((part["verified"], part["questions"]["open"]), (False, ["nnnnnnnnnn1"]))
        self.assertNotEqual(part["questions"]["offer"], asked["offer"])  # the new upload is asked anew

    def test_the_owners_presses_found_in_the_chat_settle_the_questions(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2")])
        _, asked = r.cmr("scan", "youtube", *files)
        labels = {(c["subject"], c["action"]): c["label"] for c in asked["choices"]}
        r.replies(labels[("aaaaaaaaaa2", "is-song")], "the other one is a lyric video",
                  labels[("aaaaaaaaaa1", "not-song")])
        code, out = r.cmr("scan", "youtube", *files, "--answers", asked["offer"])
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["verified"], [p["video_id"] for p in part["public"]]), (True, ["aaaaaaaaaa2"]))
        self.assertEqual([a[a.index("--platform-id") + 1] for a in out["publication_records"]], ["aaaaaaaaaa2"])

    def test_none_of_these_counts_only_when_the_chat_holds_it(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2")])
        _, asked = r.cmr("scan", "youtube", *files)
        none = next(c["label"] for c in asked["choices"] if c["action"] == "none-of-these")
        # Written in memory but never pressed: not an answer.
        recs = r.load("records.json", {})
        recs[f"offer:{SPEC}:{asked['offer']}"]["data"]["answers"] = {"*": {"label": none, "action": "none-of-these"}}
        r.save("records.json", recs)
        code, out = r.cmr("scan", "youtube", *files, "--answers", asked["offer"])
        self.assertEqual(code, 0, out)
        self.assertFalse(r.records()[SCAN_KEY]["youtube"]["verified"])
        r.replies(none)
        code, out = r.cmr("scan", "youtube", *files, "--answers", asked["offer"])
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["verified"], part["public"]), (True, []))

    def test_a_newer_question_supersedes_the_older_one_and_its_presses(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2")])
        _, first = r.cmr("scan", "youtube", *files)
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2"), cand("aaaaaaaaaa3")])
        _, second = r.cmr("scan", "youtube", *files)  # an upload new since: a newer question
        self.assertNotEqual(first["offer"], second["offer"])
        # The newer question lists everything still open, not only the new upload: the superseded one's
        # uploads are asked in it again, or the next scan would ask them anew and supersede it (review 5, R5-1).
        self.assertEqual(sorted({c["subject"] for c in second["choices"]} - {"*"}),
                         ["aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"])
        sent = len(r.messages())
        self.assertNotIn("offer", r.cmr("scan", "youtube", *files)[1])  # nothing new: nothing asked
        self.assertEqual(len(r.messages()), sent)
        none_first = next(c["label"] for c in first["choices"] if c["action"] == "none-of-these")
        r.replies(none_first)
        code, out = r.cmr("scan", "youtube", *files, "--answers", first["offer"])
        self.assertEqual((code, out["code"]), (2, "OFFER_SUPERSEDED"), out)
        code, out = r.cmr("scan", "youtube", *files, "--answers", second["offer"])
        self.assertEqual(code, 0, out)
        self.assertFalse(r.records()[SCAN_KEY]["youtube"]["verified"])  # the older press settles nothing

    # The owner's answers are remembered: a later scan, another step's or a run its dependency started,
    # reads every press made on the subject's questions, without being handed an offer (review 3, H2).
    def answered_once(self) -> ScanRun:
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1", "ask"), cand("aaaaaaaaaa2", "ask")])
        _, asked = r.cmr("scan", "youtube", *files)
        r.replies(next(c["label"] for c in asked["choices"] if c["action"] == "none-of-these"))
        self.assertEqual(r.cmr("scan", "youtube", *files, "--answers", asked["offer"])[0], 0)
        self.assertTrue(r.records()[SCAN_KEY]["youtube"]["verified"])
        self.assertEqual(r.cmr("scan", "end")[0], 0)
        return r

    def test_an_answered_upload_is_not_asked_again_by_a_later_scan(self):
        r = self.answered_once()
        sent = len(r.messages())
        self.assertEqual(r.cmr("scan", "begin")[1]["scan"], "claimed")
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1", "ask"), cand("aaaaaaaaaa2", "ask")]))
        self.assertEqual(code, 0, out)
        self.assertTrue(r.records()[SCAN_KEY]["youtube"]["verified"], out)
        self.assertEqual(len(r.messages()), sent)

    def test_a_run_its_dependency_started_reads_the_earlier_answers_and_is_verified(self):
        r = self.answered_once()
        task = r.dir / "current-task.md"
        task.write_text(task.read_text().replace("Started by: a person", "Started by: a schedule"))
        r.cmr("scan", "begin")
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1", "ask"), cand("aaaaaaaaaa2", "ask")]))
        self.assertEqual(code, 0, out)
        self.assertTrue(r.records()[SCAN_KEY]["youtube"]["verified"], out)
        self.assertTrue(r.cmr("exposure")[1]["verified"]["youtube"])

    def test_an_upload_new_since_the_answers_is_still_asked(self):
        r = self.answered_once()
        r.cmr("scan", "begin")
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [cand("aaaaaaaaaa1", "ask"), cand("aaaaaaaaaa2", "ask"), cand("nnnnnnnnnn1", "ask")]))
        self.assertEqual(code, 0, out)
        self.assertEqual([c["subject"] for c in out["choices"] if c["subject"] != "*"], ["nnnnnnnnnn1"] * 2)

    # "None of these" answers every upload its question listed, a scheduled one too (review 3, M1).
    def test_none_of_these_settles_a_listed_scheduled_upload(self):
        r = self.begun()
        files = r.youtube_files([cand("ssssssssss1", "ask", "scheduled", publish_at="2027-01-15T15:00:00Z"),
                                 cand("aaaaaaaaaa1", "ask")])
        _, asked = r.cmr("scan", "youtube", *files)
        self.assertEqual(sorted({c["subject"] for c in asked["choices"]} - {"*"}), ["aaaaaaaaaa1", "ssssssssss1"])
        r.replies(next(c["label"] for c in asked["choices"] if c["action"] == "none-of-these"))
        code, out = r.cmr("scan", "youtube", *files, "--answers", asked["offer"])
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["verified"], part["scheduled"], part["public"]), (True, [], []))

    # A scanner whose claim was taken over while it read (a lapsed lease) asks the owner nothing: its question
    # would supersede the new scanner's (review 4, L1).
    def taken_over_mid_read(self, r: ScanRun) -> None:
        rec = r.records()[SCAN_KEY]
        r.save("hooks.json", {"get-spec-context": {SCAN_KEY: {
            **rec, "claim": {**rec["claim"], "run_id": OTHER_RUN, "chat_id": OTHER_CHAT}}}})

    def test_a_scanner_taken_over_mid_read_sends_no_question(self):
        r = self.begun()
        self.taken_over_mid_read(r)
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1", "ask")]))
        self.assertEqual((code, out.get("code")), (2, "SCAN_NOT_CLAIMED"), out)
        self.assertEqual(r.messages(), [])

    def test_a_scanner_taken_over_mid_read_asks_for_no_sign_in(self):
        r = self.begun()
        r.save("session-refused.json", True)
        self.taken_over_mid_read(r)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([{"url": "https://distrokid.com/signin/",
                                                                      "text": "Sign in", "rows": []}]))
        self.assertEqual((code, out.get("code")), (2, "SCAN_NOT_CLAIMED"), out)
        self.assertEqual(r.load_lines("sessions.jsonl"), [])

    # Without --answers too, an upload the open question lists is not asked again: that would supersede
    # the question the owner may be pressing (review 4, L2).
    def test_a_pending_upload_is_not_asked_again_without_answers(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1", "ask")])
        _, asked = r.cmr("scan", "youtube", *files)
        sent = len(r.messages())
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.messages()), sent)
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["questions"]["offer"], asked["offer"])

    # An offer is recorded only once its message was sent: an unsent question never shadows the sent one (M2).
    def test_a_question_whose_message_failed_is_not_recorded_and_the_sent_one_still_counts(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1", "ask"), cand("aaaaaaaaaa2", "ask")])
        _, first = r.cmr("scan", "youtube", *files)
        r.save("send-fails.json", 1)
        more = r.youtube_files([cand("aaaaaaaaaa1", "ask"), cand("aaaaaaaaaa2", "ask"), cand("aaaaaaaaaa3", "ask")])
        self.assertNotEqual(r.cmr("scan", "youtube", *more)[0], 0)
        self.assertEqual([k for k in r.records() if k.startswith("offer:")], [f"offer:{SPEC}:{first['offer']}"])
        r.replies(next(c["label"] for c in first["choices"] if c["action"] == "none-of-these"))
        r.cmr("scan", "begin")
        files = r.youtube_files([cand("aaaaaaaaaa1", "ask"), cand("aaaaaaaaaa2", "ask")])  # the channel as first read
        code, out = r.cmr("scan", "youtube", *files, "--answers", first["offer"])
        self.assertEqual(code, 0, out)
        self.assertTrue(r.records()[SCAN_KEY]["youtube"]["verified"])

    def test_a_scheduled_run_asks_nothing(self):
        r = self.scan_run(who="schedule")
        self.assertEqual(r.cmr("scan", "begin")[0], 0)
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.messages(), [])
        self.assertFalse(r.records()[SCAN_KEY]["youtube"]["verified"])

    def test_a_dry_run_reads_and_writes_nothing(self):
        r = self.scan_run()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2")]),
                          "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["dry_run"], out["youtube"]["verified"]), (True, False))
        self.assertNotIn(SCAN_KEY, r.records())
        self.assertEqual(r.messages(), [])


class DistroKid(ScanCase):
    def test_a_signed_out_read_is_not_verified_and_asks_for_the_session_again(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([], "Sign in\nPassword")]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "not verified")
        self.assertEqual(r.load_lines("sessions.jsonl")[0][:3], ["ensure-session", "--key", "DISTROKID_COM_SESSION"])

    def test_when_the_worker_cannot_sign_in_the_owner_is_asked_to(self):
        r = self.begun()
        r.save("session-refused.json", True)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([], url="https://distrokid.com/signin/")]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))
        self.assertEqual([x[0] for x in r.load_lines("sessions.jsonl")], ["ensure-session", "request-browser-login"])
        self.assertIn("asked to sign in again", out["error"])

    def test_a_collapsed_list_is_not_verified(self):
        r = self.begun()
        p = page([row(A2, "Paper Moon")], toggle_text=COLLAPSED)  # five of forty shown
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([p]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))

    def test_another_releases_recorded_album_missing_from_the_list_does_not_stop_this_one(self):
        # A release taken down leaves My Music; its record keeps the album id. That is the other release's
        # question: the list is whole by its button, and this release is read as usual.
        r = self.begun()
        r.put(f"release:{OTHER_SPEC}", {"spec": OTHER_SPEC, "title": "Paper Moon", "albumuuid": A3})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "absent")

    def test_this_releases_recorded_album_missing_from_the_list_is_asked_about_this_release(self):
        # The release's own album is not on My Music (taken down, or a wrong record): its state is the
        # owner's to say, so it is not verified until he answers, and nothing is taken as absent.
        for key, data in ((f"release:{SPEC}", {"spec": SPEC, "albumuuid": A3}),
                          ("publish:distrokid:night-bus", {"albumuuid": A3, "status": "published"})):
            r = self.begun()
            r.put(key, data)
            files = r.distrokid_files([page([row(A2, "Paper Moon")])])
            code, out = r.cmr("scan", "distrokid", *files)
            self.assertEqual(code, 0, out)
            part = r.records()[SCAN_KEY]["distrokid"]
            self.assertEqual((part["state"], part["question"]["open"]), ("not verified", [A3]), key)
            self.assertIn(A3, part["reason"])
            choice = next(c for c in out["choices"] if c["action"] == "album-gone")
            r.replies(choice["label"])
            code, out = r.cmr("scan", "distrokid", *files, "--answers", out["offer"])
            self.assertEqual(code, 0, out)
            self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "absent", key)

    def test_a_whole_list_without_the_song_is_absent(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "absent")

    def test_a_listed_song_needs_its_release_page_before_anything_is_written(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A1, "Night Bus")])]))
        self.assertEqual((code, out["next"], out["albumuuid"]), (0, "release-page", A1))
        self.assertNotIn("distrokid", r.records()[SCAN_KEY])

    def test_a_release_page_of_another_album_is_refused(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files(
            [page([row(A1, "Night Bus")])], release(f"Release date: 2027-01-15\n{ReleaseText.FULL}", uuid=A2)))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_PAGE"))

    def test_a_released_song_records_its_facts_and_its_date_wins(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files(
            [page([row(A1, "Night Bus"), row(A2, "Paper Moon")])], live_page()))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["distrokid"]
        self.assertEqual({k: part[k] for k in ("state", "albumuuid", "release_date", "upc", "isrc", "stores")},
                         {"state": "live", "albumuuid": A1, "release_date": "2026-02-27", "upc": "123456789012",
                          "isrc": "QZABC2600001", "stores": 26})
        evidence = (r.state / "s3" / part["evidence_s3_key"]).read_text()
        self.assertIn("Night Bus", evidence)
        self.assertNotIn("Paper Moon", evidence)  # this release's text only
        argv = out["release_write"]
        self.assertEqual(argv[:4], ["update", "--key", f"release:{SPEC}", "--set"])
        sets = [argv[i + 1] for i, x in enumerate(argv) if x == "--set"]
        self.assertIn("date=2026-02-27", sets)
        self.assertIn("status=committed", sets)
        self.assertIn("distributor_state=live", sets)
        # A live song is never pitched; this release says so already, so nothing is rewritten for it.
        self.assertNotIn("pitch_ok=false", sets)
        moves = [json.loads(argv[i + 1].split("=", 1)[1]) for i, x in enumerate(argv) if x == "--append"]
        self.assertEqual((moves[0]["from"], moves[0]["to"]), ("2027-01-15", "2026-02-27"))
        self.assertEqual(out["date_changed"], {"from": "2027-01-15", "to": "2026-02-27"})

    def test_the_read_records_the_title_it_was_matched_under(self):
        r = self.begun()
        r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["title_tokens"], ["night", "bus"])

    def test_a_new_release_is_read_under_the_songs_title_on_the_instance_never_a_title_given(self):
        # Task 1 names the instance after the approved song before the distributor is read; that name is
        # the only title a release without its record is read under.
        r = self.begun()
        recs = r.load("records.json", {})
        del recs[f"release:{SPEC}"]
        r.save("records.json", recs)
        r.save("spec.json", {"spec_id": SPEC, "spec_name": "Glass Harbor", "title": "Glass Harbor"})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["title_tokens"], ["glass", "harbor"])
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]),
                          "--title", "Paper Moon")
        self.assertNotEqual(code, 0, out)

    def test_an_instance_name_without_words_gives_no_title(self):
        r = self.begun()
        recs = r.load("records.json", {})
        del recs[f"release:{SPEC}"]
        r.save("records.json", recs)
        r.save("spec.json", {"spec_id": SPEC, "spec_name": "—", "title": "—"})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_MISSING"))

    def test_a_list_not_whole_does_not_ask_for_a_sign_in(self):
        # Only a page that is not the signed-in account's asks for the session: a short list is no
        # sign-in problem, and asking the owner to sign in again would not fix it.
        r = self.begun()
        p = page([row(A2, "Paper Moon")], toggle_text=COLLAPSED)  # five of forty shown
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([p]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))
        self.assertEqual(r.load_lines("sessions.jsonl"), [])

    def test_the_sign_in_request_is_throttled_per_account_across_releases(self):
        r = self.begun()
        r.save("session-refused.json", True)
        signed_out = r.distrokid_files([page([], "Sign in\nPassword")])
        r.cmr("scan", "distrokid", *signed_out)
        # The release's own part is gone (another release of the same account): the owner was asked already.
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "claim": r.records()[SCAN_KEY]["claim"]})
        r.cmr("scan", "distrokid", *signed_out)
        asked = [x[0] for x in r.load_lines("sessions.jsonl")]
        self.assertEqual(asked.count("request-browser-login"), 1, asked)
        self.assertIn("session-request:DISTROKID_COM_SESSION", r.records())

    def test_before_the_dry_scan_confirms_the_wording_nothing_is_absent(self):
        r = self.begun()
        r.save("wording-unconfirmed.json", True)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"), out)
        self.assertIn("dry scan", r.records()[SCAN_KEY]["distrokid"]["reason"])
        self.assertEqual(r.load_lines("sessions.jsonl"), [])

    # Only "absent" needs a whole list; a lone clean entry, confirmed on its own release page, is the song's
    # listing whatever else the list holds, so listed releases are read before the wording is confirmed (H6).
    def test_a_lone_clean_entry_on_a_list_not_proven_whole_is_listed_once_its_page_confirms_it(self):
        r = self.begun()
        r.save("wording-unconfirmed.json", True)
        lst = [page([row(A1, "Night Bus"), row(A2, "Paper Moon")])]
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files(lst))
        self.assertEqual((code, out.get("next")), (0, "release-page"), out)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files(lst, live_page()))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["distrokid"]
        self.assertEqual((part["state"], part["list_whole"]), ("live", False))

    # A second entry of the song further down a list not proven whole is unseen, so the listing counts as
    # out but its date is never written from it (review 4, L3).
    def test_a_lone_entry_on_a_list_not_proven_whole_writes_no_date(self):
        r = self.begun()
        r.save("wording-unconfirmed.json", True)
        lst = [page([row(A1, "Night Bus"), row(A2, "Paper Moon")])]
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files(lst, live_page()))
        self.assertEqual(code, 0, out)
        self.assertIsNone(out.get("release_write"), out)
        self.assertEqual(out["action"], "keep")
        self.assertTrue(r.cmr("exposure")[1]["out"])

    def test_two_entries_on_a_list_not_proven_whole_are_not_verified(self):
        r = self.begun()
        r.save("wording-unconfirmed.json", True)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A1, "Night Bus"),
                                                                         row(A2, "Night Bus (Acoustic)")])]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"), out)
        self.assertEqual(r.messages(), [])

    # A sign-in request is for a signed-out page only, and says so only when it was sent (review 3, L1).
    def test_an_error_page_asks_for_no_sign_in(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([], "403 Forbidden", status=403)]))
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"), out)
        self.assertEqual(r.load_lines("sessions.jsonl"), [])
        self.assertNotIn("session", out["error"])

    def test_a_request_held_back_by_the_half_day_is_not_said_to_be_sent(self):
        r = self.begun()
        r.save("session-refused.json", True)
        signed_out = r.distrokid_files([page([], "Sign in\nPassword")])
        r.cmr("scan", "distrokid", *signed_out)
        r.cmr("scan", "begin")
        code, out = r.cmr("scan", "distrokid", *signed_out)
        self.assertNotIn("asked for again", out["error"])
        self.assertIn("asked to sign in", out["error"])

    def test_two_steps_asking_at_once_send_one_request(self):
        # The other step's request record lands between this one's read and its write: this one sends none.
        r = self.begun()
        r.save("session-refused.json", True)
        r.save("race.json", {"session-request:DISTROKID_COM_SESSION": {
            "v": 1, "requested_at": "2026-12-09T00:00:00.000Z", "domain": "distrokid.com"}})
        r.cmr("scan", "distrokid", *r.distrokid_files([page([], "Sign in\nPassword")]))
        asked = [x[0] for x in r.load_lines("sessions.jsonl")]
        self.assertNotIn("request-browser-login", asked)

    def test_none_of_these_settles_only_the_entries_the_question_listed(self):
        r = self.begun()
        two = [page([row(A1, "Night Bus"), row(A2, "Night Bus (Acoustic)")])]
        _, asked = r.cmr("scan", "distrokid", *r.distrokid_files(two))
        r.replies(next(c["label"] for c in asked["choices"] if c["action"] == "none-of-these"))
        three = [page([row(A1, "Night Bus"), row(A2, "Night Bus (Acoustic)"), row(A3, "Night Bus (Live)")])]
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files(three), "--answers", asked["offer"])
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["distrokid"]
        self.assertEqual(part["state"], "not verified")
        self.assertEqual(part["question"]["open"], [A3])
        self.assertEqual([c["subject"] for c in out["choices"] if c["subject"] != "*"], [A3])  # asked anew
        # Once the new entry is gone again, the first answer settles the two it listed.
        r.cmr("scan", "distrokid", *r.distrokid_files(two), "--answers", out["offer"])
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "absent")

    def test_an_entry_another_release_holds_is_asked_never_taken(self):
        r = self.begun()
        r.put(f"release:{OTHER_SPEC}", {"v": 1, "spec": OTHER_SPEC, "date": "2025-05-02", "time": "10:00",
                                        "title": "Night Train", "pitch_ok": False, "status": "committed",
                                        "albumuuid": A1, "held_at": "2025-04-01T00:00:00Z",
                                        "source": "Create Music Release"})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A1, "Night Bus")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "not verified")
        self.assertTrue(any("2025-05-02" in c["label"] for c in out["choices"]), out)

    def test_a_song_sharing_its_title_with_another_release_is_asked(self):
        r = self.begun()
        r.put(f"release:{OTHER_SPEC}", {"v": 1, "spec": OTHER_SPEC, "date": "2025-05-02", "time": "10:00",
                                        "title": "Night Bus", "pitch_ok": False, "status": "committed",
                                        "held_at": "2025-04-01T00:00:00Z", "source": "Create Music Release"})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A1, "Night Bus")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "not verified")

    def test_a_second_failed_read_does_not_ask_the_owner_to_sign_in_again(self):
        r = self.begun()
        r.save("session-refused.json", True)
        signed_out = r.distrokid_files([page([], "Sign in\nPassword")])
        r.cmr("scan", "distrokid", *signed_out)
        r.cmr("scan", "begin")  # a retry: the refused read ended the first claim
        r.cmr("scan", "distrokid", *signed_out)
        asked = [x[0] for x in r.load_lines("sessions.jsonl")]
        self.assertEqual(asked.count("request-browser-login"), 1, asked)
        self.assertEqual(asked.count("ensure-session"), 2, asked)

    def test_the_reread_before_a_submit_claims_reads_and_answers_fresh(self):
        # Distribute single to DistroKid, right before claim-intent: begin, read, end, then the act's check.
        r = self.scan_run()
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "distrokid": {
            "state": "absent", "as_of": "2026-12-01T00:00:00.000Z", "title_tokens": ["night", "bus"]}})
        code, out = r.cmr("exposure", "--fresh-for", "submit")
        self.assertEqual((code, out["code"]), (2, "SCAN_STALE"))
        self.assertEqual(r.cmr("scan", "begin")[1]["scan"], "claimed")
        self.assertEqual(r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))[0], 0)
        self.assertEqual(r.cmr("scan", "end")[0], 0)
        code, out = r.cmr("exposure", "--fresh-for", "submit")
        self.assertEqual((code, out["distrokid"]["state"]), (0, "absent"), out)

    def test_two_entries_go_to_the_owner(self):
        r = self.begun()
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A1, "Night Bus"),
                                                                         row(A2, "Night Bus (Acoustic)")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["state"], "not verified")
        labels = [b["label"] for b in r.messages()[-1]["buttons"]]
        self.assertTrue(any("None of these" in x for x in labels))


class Title(ScanCase):
    """The title a release is read under is bound to the song (review 3, H5): the instance's name, Task 1's
    approved title (its summary's Title row) and the release record's title agree, or the owner says
    which is the song's. A name the owner changed in the list, or a rename that failed, is never read as
    the song's title."""

    def unrecorded(self, name: str, task_one: str | None, **kw) -> ScanRun:
        r = self.begun(**kw)
        recs = r.load("records.json", {})
        del recs[f"release:{SPEC}"]
        r.save("records.json", recs)
        r.save("spec.json", {"spec_id": SPEC, "spec_name": name, "title": task_one})
        return r

    def test_an_instance_name_that_is_not_task_ones_title_is_put_to_the_owner(self):
        r = self.unrecorded("Glass Harbor", "Night Bus")
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)
        labels = [b["label"] for b in r.messages()[-1]["buttons"]]
        self.assertTrue(any("Night Bus" in x for x in labels) and any("Glass Harbor" in x for x in labels), labels)
        self.assertNotIn("distrokid", r.records()[SCAN_KEY])

    def test_the_owners_press_binds_the_title_and_is_remembered(self):
        r = self.unrecorded("Glass Harbor", "Night Bus")
        _, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        r.replies(next(b["label"] for b in r.messages()[-1]["buttons"] if "Night Bus" in b["label"]))
        r.cmr("scan", "begin")
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["title_tokens"], ["night", "bus"])
        self.assertEqual(len(r.messages()), 1)  # asked once

    def test_a_release_record_whose_title_is_not_task_ones_is_asked(self):
        r = self.begun()
        r.save("spec.json", {"spec_id": SPEC, "spec_name": "Night Train", "title": "Night Train"})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)

    # Task 1 names the instance after the song once its title is known (1.7a), so with no Title row and
    # no recorded title the name is the song's title only as a candidate: it binds the release when a row
    # or a video is found under it, and when nothing is, the owner is asked; it never reads as "absent"
    # (review 6, R6-1). The platform's default names are asked at once.
    def test_without_task_ones_title_a_name_that_finds_the_song_is_its_title(self):
        r = self.unrecorded("Glass Harbor", None)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A1, "Glass Harbor"),
                                                                       row(A2, "Paper Moon")])]))
        self.assertEqual((code, out.get("next"), out.get("albumuuid")), (0, "release-page", A1), out)
        self.assertEqual(r.messages(), [])

    def test_without_task_ones_title_a_name_that_finds_nothing_is_asked_never_absent(self):
        names = ("Glass Harbor", "Create Music Release — {date}", "Create Music Release (2)",
                 "Create Music Release copy", "Release 12/10/2026", "New release")
        for name in names:
            with self.subTest(name=name):
                r = self.unrecorded(name, None)
                code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
                self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)
                self.assertNotEqual(((r.records().get(SCAN_KEY) or {}).get("distrokid") or {}).get("state"), "absent")
                r.cmr("scan", "begin")
                code, out = r.cmr("scan", "youtube", *r.youtube_files([]))
                self.assertEqual((code, out.get("code")), (2, "TITLE_UNCONFIRMED"), out)

    def test_a_renamed_recipes_old_name_is_asked(self):
        r = self.unrecorded("Create Music Release", None)
        r.save("templates.json", [{"specTemplateId": "elsewhere", "name": "Music Release v2"}])
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)

    def test_a_name_the_song_was_found_under_on_distrokid_reads_the_channel_as_it_is(self):
        # The distributor listed the song under the name: the title is bound, and a channel without the
        # song is a channel without it.
        r = self.unrecorded("Glass Harbor", None)
        r.put(SCAN_KEY, {**r.records()[SCAN_KEY], "distrokid": {
            "state": "live", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["glass", "harbor"],
            "albumuuid": A1}})
        code, out = r.cmr("scan", "youtube", *r.youtube_files([]))
        self.assertEqual(code, 0, out)

    def test_a_name_the_platform_gave_is_still_asked(self):
        for name in ("Create Music Release", "Create Music Release · 12/10/2026", "Create Music Release 2026-12-10"):
            with self.subTest(name=name):
                r = self.unrecorded(name, None)
                code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Create Music Release")])]))
                self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)

    def test_when_the_recipes_name_cannot_be_read_the_name_is_asked(self):
        r = self.unrecorded("Glass Harbor", None)
        r.save("templates.json", None)  # find-spec-template refuses
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)

    def test_a_recorded_title_other_than_the_name_is_still_asked_without_task_ones(self):
        r = self.begun()
        r.save("spec.json", {"spec_id": SPEC, "spec_name": "Glass Harbor", "title": None})
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)

    def test_task_one_reads_under_the_name_it_set_in_this_run(self):
        # Task 1 renamed the instance after the song the owner approved in this run (1.7a); an earlier
        # pass's Title row is the old title of a song being redone.
        r = self.unrecorded("Glass Harbor", "Night Bus", title="Create text content")
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["distrokid"]["title_tokens"], ["glass", "harbor"])

    def test_a_scheduled_run_with_an_unconfirmed_title_stops_and_asks_nothing(self):
        r = self.unrecorded("Glass Harbor", "Night Bus", who="schedule")
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)
        self.assertEqual(r.messages(), [])

    def test_ensure_release_takes_no_read_made_under_another_title_without_a_record(self):
        r = self.unrecorded("Night Bus", "Night Bus")
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "distrokid": {
            "state": "absent", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["working", "title"]}})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"), out)

    def test_the_channels_part_records_the_title_it_was_read_under(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["title_tokens"], ["night", "bus"])


class ReleaseText:
    FULL = "UPC: 123456789012\nISRC: QZABC2600001\nUploaded: February 15, 2026"
    LIVE = f"Release date: February 27, 2026\n{FULL}\nLive in 26 stores"


def live_page() -> dict:
    """A live release page: its state is the status card's sentence and class, as the live page shows it; a
    page without them states nothing (test_distrokid.LiveReleasePage)."""
    return {**release(ReleaseText.LIVE), "status_block": f"{DELIVERED}\n{EDIT}", "status_class": LIVE_CLASS}


def fresh() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EnsureRelease(ScanCase):
    def scanned(self, r: ScanRun, distrokid: dict) -> None:
        rec = r.records().get(SCAN_KEY) or {"v": 1, "generation": 1}
        r.put(SCAN_KEY, {**rec, "distrokid": {"title_tokens": ["night", "bus"], **distrokid,
                                              "as_of": distrokid.get("as_of") or fresh()}})

    def test_an_absent_read_from_an_earlier_run_proposes_nothing(self):
        r = self.scan_run()
        recs = r.load("records.json", {})
        del recs[f"release:{SPEC}"]
        r.save("records.json", recs)
        self.scanned(r, {"state": "absent", "as_of": "2026-11-01T00:00:00.000Z"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))
        self.assertIn("again", out["error"])

    def test_a_read_made_for_another_title_is_no_read(self):
        r = self.scan_run()
        self.scanned(r, {"state": "absent", "title_tokens": ["working", "title"]})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))
        self.assertEqual(r.cmr("exposure")[1]["verified"]["distrokid"], False)

    def test_a_scheduled_release_already_recorded_as_such_is_kept(self):
        r = self.scan_run()
        r.held("2027-01-15", "committed")
        recs = r.load("records.json", {})
        recs[f"release:{SPEC}"]["data"].update(distributor_state="scheduled", albumuuid=A1, pitch_ok=True,
                                               submitted_at="2026-12-01T00:00:00Z")
        r.save("records.json", recs)
        self.scanned(r, {"state": "scheduled", "albumuuid": A1, "release_date": "2027-01-15",
                         "upload_date": "2026-12-01"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["action"]), (0, "keep"), out)

    def test_a_live_release_recorded_as_pitchable_is_turned_off_for_the_pitch(self):
        r = self.scan_run()
        r.held("2026-02-27", "committed")
        recs = r.load("records.json", {})
        recs[f"release:{SPEC}"]["data"].update(distributor_state="live", albumuuid=A1, pitch_ok=True)
        r.save("records.json", recs)
        self.scanned(r, {"state": "live", "albumuuid": A1, "release_date": "2026-02-27"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["action"]), (0, "update"), out)
        self.assertIn("pitch_ok=false", out["argv"])

    def test_a_dropped_release_the_distributor_lists_is_committed_and_said(self):
        r = self.scan_run()
        r.held("2027-01-15", "dropped")
        self.scanned(r, {"state": "scheduled", "albumuuid": A1, "release_date": "2027-01-15"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["action"]), (0, "update"), out)
        self.assertIn("status=committed", out["argv"])
        self.assertIn("dropped", out["note"])

    def test_no_date_is_proposed_while_the_distributor_is_unread(self):
        r = self.scan_run()
        recs = r.load("records.json", {})
        del recs[f"release:{SPEC}"]
        r.save("records.json", recs)
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))
        self.scanned(r, {"state": "not verified", "reason": "signed out"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["code"]), (2, "DISTROKID_NOT_VERIFIED"))

    def test_absent_everywhere_and_no_record_proposes(self):
        r = self.scan_run()
        recs = r.load("records.json", {})
        del recs[f"release:{SPEC}"]
        r.save("records.json", recs)
        self.scanned(r, {"state": "absent"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["action"]), (0, "propose"))

    def test_absent_with_a_record_keeps_it(self):
        r = self.scan_run()
        self.scanned(r, {"state": "absent"})
        self.assertEqual(r.cmr("ensure-release")[1]["action"], "keep")

    def test_a_committed_date_is_overwritten_by_the_distributors_and_moved(self):
        r = self.scan_run()
        r.held("2027-01-22", "committed")
        self.scanned(r, {"state": "scheduled", "albumuuid": A1, "release_date": "2027-01-15",
                         "upload_date": "2026-12-01"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["action"]), (0, "update"))
        self.assertIn("date=2027-01-15", out["argv"])
        self.assertNotIn("pitch_ok=false", out["argv"])  # a scheduled song may still be pitched: the owner's word
        self.assertTrue(any(x.startswith("moves=") and "2027-01-22" in x for x in out["argv"]))

    def test_a_song_only_on_the_distributor_gets_a_full_release_record(self):
        r = self.scan_run()
        recs = r.load("records.json", {})
        del recs[f"release:{SPEC}"]
        r.save("records.json", recs)
        self.scanned(r, {"state": "live", "albumuuid": A1, "release_date": "2026-02-27", "upload_date": "2026-02-15",
                         "entry_title": "Night Bus"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["action"]), (0, "write"))
        argv = out["argv"]
        flags = dict(zip(argv[2::2], argv[3::2]))
        for f in ("--spec", "--date", "--time", "--title", "--pitch-ok", "--status", "--held-at", "--source"):
            self.assertIn(f, flags)
        self.assertEqual((flags["--date"], flags["--time"], flags["--status"], flags["--pitch-ok"],
                          flags["--distributor-state"], flags["--albumuuid"], flags["--title"]),
                         ("2026-02-27", "10:00", "committed", "false", "live", A1, "Night Bus"))
        self.assertTrue(flags["--submitted-at"].startswith("2026-02-15"))
        self.assertEqual(argv[-1], "--if-absent")

    def test_the_same_date_changes_nothing(self):
        r = self.scan_run()
        r.held("2027-01-15", "committed")
        self.scanned(r, {"state": "scheduled", "albumuuid": A1, "release_date": "2027-01-15",
                         "as_of": "2026-12-09T00:00:00Z"})
        code, out = r.cmr("ensure-release")
        self.assertEqual((code, out["action"]), (0, "update"))  # the state and album id are still recorded
        self.assertFalse(any(x.startswith("moves=") for x in out["argv"]))
        self.assertNotIn("date=2027-01-15", out["argv"])


# The released songs the scan read as having no full video: a song of two to three minutes, its full
# video a second or two longer and titled the way the recipe builds titles, `Artist – Song (format)
# SubGenre` (song's seconds, video's seconds, subgenre).
SHORT_SONGS = ((149.2, 150, "Melodic Emo-Trap"), (125.6, 126, "Melodic Trap"), (146.96, 148, "Melodic Trap"),
               (165.0, 166, "Melodic Trap"), (155.0, 156, "Melodic Trap"), (160.96, 162, "Melodic Trap"),
               (123.6, 124, "Club Trap"))


class ShortSongs(ScanCase):
    """A song under three minutes has a full video under YouTube's 180-second Short limit.

    The scan took the format of every `ask` upload from that limit, and a subgenre after the title makes
    an upload `ask`: a released song's recorded full video read as a Short, so the release read as having
    no full video. "Distribute video to YouTube" then answered "upload" for a public song, and "Create
    music story shorts" stopped at MAIN_VIDEO_MISSING. The format now comes from the matcher, which takes
    it from the release's own record, else from the song's length; and the subgenre is given to it, so the
    recipe's own titles are the song's.
    """

    def short_song(self, song: float, *, subgenre: str | None = None, task_two: bool = True) -> ScanRun:
        r = self.begun()
        r.put(f"asset:{SPEC}:audio-final-1", {**r.records()[f"asset:{SPEC}:audio-final-1"], "duration_s": song})
        if subgenre:
            r.save("spec.json", {"spec_id": SPEC, "spec_name": "Night Bus", "title": "Night Bus",
                                 **({"subgenre": subgenre} if task_two else {})})
        return r

    def full(self, vid: str, seconds: float, sub: str, **kw) -> dict:
        return cand(vid, kw.pop("cls", "ask"), seconds=seconds, title=f"{ARTIST} – Night Bus (Official Music Video) {sub}",
                    held=kw.pop("held", "full-16x9"), fmt=kw.pop("fmt", "long"), **kw)

    def upload_answer(self, r: ScanRun) -> str:
        code, out = r.cmr("exposure", "--fresh-for", "upload")
        self.assertEqual(code, 0, out)
        return out["upload"]

    def test_each_released_short_songs_recorded_full_video_keeps_it_out(self):
        for song, seconds, sub in SHORT_SONGS:
            with self.subTest(sub=sub, seconds=seconds):
                r = self.short_song(song)
                code, out = r.cmr("scan", "youtube", *r.youtube_files([self.full("aaaaaaaaaa1", seconds, sub)]))
                self.assertEqual(code, 0, out)
                part = r.records()[SCAN_KEY]["youtube"]
                self.assertEqual([(v["video_id"], v["format"]) for v in part["public"]], [("aaaaaaaaaa1", "long")])
                self.assertEqual(self.upload_answer(r), "full-out")

    def test_a_new_short_release_once_public_stays_out(self):
        # The release's own Task 6 proposed its full video and the worker handed it off; on the release day
        # it turns public.
        r = self.short_song(149.2, subgenre="Melodic Trap")
        for status, item in (("scheduled", pub("nnnnnnnnnn1", state="handed_off", visibility=None)),
                             ("public", pub("nnnnnnnnnn1"))):
            with self.subTest(status=status):
                c = self.full("nnnnnnnnnn1", 150, "Melodic Trap", status=status, held=None, fmt="short",
                              publish_at="2027-01-15T15:00:00Z" if status == "scheduled" else None)
                code, out = r.cmr("scan", "youtube", *r.youtube_files([c], publications=[item]))
                self.assertEqual(code, 0, out)
                self.assertEqual(self.upload_answer(r), "full-out")

    def test_the_releases_subgenre_is_given_to_the_matcher(self):
        cases = {"from Generate audio's Subgenre row": (dict(subgenre="Melodic Trap"), None, ["Melodic Trap"]),
                 "from the subgenre record": (dict(subgenre="Club Trap", task_two=False), "Club Trap", ["Club Trap"]),
                 "the row before the record": (dict(subgenre="Melodic Trap"), "Club Trap", ["Melodic Trap"]),
                 "none known": ({}, None, [])}
        for name, (kw, record, want) in cases.items():
            with self.subTest(name):
                r = self.short_song(149.2, **kw)
                if record:
                    r.put(f"audio:{SPEC}:subgenre", {"subgenre": record})
                code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
                self.assertEqual(code, 0, out)
                argv = r.match_calls()[-1]["argv"]
                self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--ignore"], want)

    def test_what_reads_already_out_today_stays_so(self):
        cases = {
            "a recorded full video over three minutes, its title asked": [self.full("aaaaaaaaaa1", 239, "Trap Soul")],
            "a recorded full video, its title the song's": [cand("aaaaaaaaaa1", held="full-16x9")],
            "the one public full video, unrecorded (written)": [cand("aaaaaaaaaa1")],
            "a recorded full video scheduled": [cand("aaaaaaaaaa1", status="scheduled", held="full-16x9",
                                                     publish_at="2027-01-15T15:00:00Z")],
            "an older per-format row's full video": [cand("aaaaaaaaaa1", "ask", seconds=199,
                                                          held="full-16x9", fmt="long")],
            "a full video and its Shorts": [cand("aaaaaaaaaa1", held="full-16x9"),
                                            cand("aaaaaaaaaa2", "short", seconds=60, held="short-9x16")],
        }
        for name, cands in cases.items():
            with self.subTest(name):
                r = self.begun()
                code, out = r.cmr("scan", "youtube", *r.youtube_files(cands))
                self.assertEqual(code, 0, out)
                self.assertEqual(self.upload_answer(r), "full-out")

    def test_an_older_per_format_rows_full_video_of_a_short_song_is_out(self):
        r = self.short_song(149.2)
        code, out = r.cmr("scan", "youtube", *r.youtube_files([
            self.full("aaaaaaaaaa1", 150, "Melodic Trap", held="full-16x9")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.upload_answer(r), "full-out")

    def test_shorts_alone_still_leave_the_full_video_to_upload(self):
        r = self.short_song(149.2)
        code, out = r.cmr("scan", "youtube", *r.youtube_files([
            cand("aaaaaaaaaa1", "ask", seconds=60, held="short-9x16", fmt="short",
                 title=f"{ARTIST} – Night Bus (Visualizer) Melodic Trap"),
            cand("aaaaaaaaaa2", "short", seconds=30, held="short-9x16", fmt="short")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.upload_answer(r), "upload")

    def test_a_second_full_video_beside_a_recorded_short_songs_one_is_asked_never_written(self):
        # The recorded one counts as the release's public full video whatever its class, so a re-upload
        # of the song is the owner's to place.
        r = self.short_song(149.2)
        code, out = r.cmr("scan", "youtube", *r.youtube_files([
            self.full("aaaaaaaaaa1", 150, "Melodic Trap"), cand("aaaaaaaaaa2", seconds=150, fmt="long")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["publication_records"], [])
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["questions"]["open"], ["aaaaaaaaaa2"])

    def test_a_video_the_owner_names_as_the_song_is_written_in_the_matchers_format(self):
        r = self.short_song(149.2)
        files = r.youtube_files([self.full("aaaaaaaaaa1", 150, "Melodic Trap", held=None, fmt_from="length")])
        _, asked = r.cmr("scan", "youtube", *files)
        r.replies(next(c["label"] for c in asked["choices"] if c["action"] == "is-song"))
        code, out = r.cmr("scan", "youtube", *files, "--answers", asked["offer"])
        self.assertEqual(code, 0, out)
        argv = out["publication_records"][0]
        self.assertEqual(argv[argv.index("--format") + 1], "long")
        self.assertEqual(self.upload_answer(r), "full-out")

    def test_a_video_of_unknown_length_the_owner_names_is_out_but_not_written(self):
        # Its format is a guess until YouTube states its length: counted long for "is it out", never
        # written as a record, which would make the guess permanent.
        r = self.short_song(149.2)
        files = r.youtube_files([cand("aaaaaaaaaa1", "ask", seconds=None, fmt="long", fmt_from="length")])
        _, asked = r.cmr("scan", "youtube", *files)
        r.replies(next(c["label"] for c in asked["choices"] if c["action"] == "is-song"))
        code, out = r.cmr("scan", "youtube", *files, "--answers", asked["offer"])
        self.assertEqual(code, 0, out)
        self.assertEqual(out["publication_records"], [])
        self.assertEqual([v["video_id"] for v in r.records()[SCAN_KEY]["youtube"]["public"]], ["aaaaaaaaaa1"])

    def test_the_spec_context_is_read_once_per_scan(self):
        r = self.short_song(149.2, subgenre="Melodic Trap")
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.load_lines("spec-context-calls.jsonl")), 1)

    def test_a_matcher_that_gives_no_format_is_refused(self):
        r = self.begun()
        c = cand("aaaaaaaaaa1", "ask", seconds=150)
        del c["format"]
        code, out = r.cmr("scan", "youtube", *r.youtube_files([c]))
        self.assertEqual((code, out["code"]), (2, "MATCH_FAILED"), out)


class Publications(ScanCase):
    """The scan reads what went out from the publications (ADR-689; youtube-records' contract, rules 17, 19).

    No run writes a `publish:<videoId>` record any more, so the matcher is given the run's unfiltered
    `list-publications` answer: a video an item of this release's set names is this release's own whatever
    its title says, one another set the run reaches holds (the Mix's, a refresh's) is excluded, and what the
    owner says is this release's and the queue does not hold is handed back as `record-publication` calls.
    """

    def flags(self, argv: list[str]) -> dict:
        return dict(zip(argv[0::2], argv[1::2]))

    def test_the_matcher_is_given_the_publications_and_the_video_this_set_names_is_its_own(self):
        r = self.begun()
        held = cand("aaaaaaaaaa1", "ask", title="Night Bus drops Sat")
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [held], publications=[pub("aaaaaaaaaa1", state="verified", visibility=None)]))
        self.assertEqual(code, 0, out)
        argv = r.match_calls()[-1]["argv"]
        self.assertEqual(argv[argv.index("--publications-file") + 1], "publications.json")
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual(([p["video_id"] for p in part["public"]], part["verified"]), (["aaaaaaaaaa1"], True))
        self.assertNotIn("questions", part)
        self.assertEqual(out["publication_records"], [])
        self.assertNotIn("publish_writes", out)
        self.assertEqual([(f["role"], f["video_id"]) for f in part["publications"]], [("full-16x9", "aaaaaaaaaa1")])

    def test_a_video_another_set_holds_is_excluded(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [cand("aaaaaaaaaa1")], publications=[pub("aaaaaaaaaa1", "mix-long", set_key=f"mix:{OTHER_SPEC}")]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual((part["public"], [e["video_id"] for e in part["excluded"]]), ([], ["aaaaaaaaaa1"]))
        self.assertEqual(out["publication_records"], [])

    def test_without_the_publications_nothing_is_matched(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1")])
        at = files.index("--publications-file")
        code, out = r.cmr("scan", "youtube", *files[:at], *files[at + 2:])
        self.assertEqual((code, out["code"]), (2, "USAGE"), out)
        self.assertNotIn("youtube", r.records()[SCAN_KEY])

    def test_an_item_handed_off_reads_scheduled_and_a_published_one_by_its_visibility(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [cand("aaaaaaaaaa1", status="private"), cand("aaaaaaaaaa2", "short", seconds=60, status="private")],
            publications=[pub("aaaaaaaaaa1", state="handed_off", visibility=None),
                          pub("aaaaaaaaaa2", "short-9x16", visibility="unlisted")]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual([s["video_id"] for s in part["scheduled"]], ["aaaaaaaaaa1"])
        self.assertEqual([(v["video_id"], v["status"]) for v in part["private"]], [("aaaaaaaaaa2", "unlisted")])
        self.assertEqual(part["public"], [])

    def confirmed(self, r: ScanRun, files: list[str]) -> tuple[int, dict]:
        """The scan, the owner's press on every is-song button it sent, and the scan again with his answers."""
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual(code, 0, out)
        r.replies(*[c["label"] for c in out["choices"] if c["action"] == "is-song"])
        return r.cmr("scan", "youtube", *files, "--answers", out["offer"])

    def test_the_one_public_full_video_the_queue_does_not_hold_is_handed_back_as_record_publication(self):
        r = self.begun()
        r.put(f"release:{SPEC}", {**r.records()[f"release:{SPEC}"], "idea": "night-bus"})
        code, out = self.confirmed(r, r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual(code, 0, out)
        [argv] = out["publication_records"]
        self.assertEqual(self.flags(argv), {
            "--set-key": f"release:{SPEC}", "--label": "Night Bus", "--origin": "scan", "--outcome": "verified",
            "--destination-id": YOUTUBE_DESTINATION, "--role": "full-16x9", "--format": "long",
            "--idea": "night-bus", "--platform-id": "aaaaaaaaaa1",
            "--platform-url": "https://www.youtube.com/watch?v=aaaaaaaaaa1"})
        self.assertIn("ai-integration record-publication", out["next"])
        self.assertFalse(any(k.startswith("publish:") for k in r.records()))

    def test_a_role_an_item_already_out_holds_is_recorded_as_its_next_number(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("bbbbbbbbbb1")],
                                publications=[pub("bbbbbbbbbb1"), pub(None, "full-16x9-2", state="rejected")])
        code, out = self.confirmed(r, files)
        self.assertEqual(code, 0, out)
        self.assertEqual([self.flags(a)["--role"] for a in out["publication_records"]], ["full-16x9-2"])

    def test_a_role_an_item_not_yet_out_holds_is_the_owners_conflict_never_a_second_number(self):
        # Recorded beside a proposed full video, the video would go out twice once he approves the proposal.
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1")], publications=[pub(None, state="approved", visibility=None)])
        code, out = self.confirmed(r, files)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["publication_records"], [])
        self.assertEqual([(c["video_id"], c["role"], c["state"]) for c in out["role_conflicts"]],
                         [("aaaaaaaaaa1", "full-16x9", "approved")])
        self.assertIn("Publishing", out["next"])

    def test_a_role_held_at_another_destination_is_free_at_this_one(self):
        # The queue keeps one live item per destination and role: another channel's full video is no conflict.
        r = self.begun()
        other = {**pub(None, state="approved", visibility=None), "destinationId": "f0f0f0f0-0000-4000-8000-00000000000c"}
        code, out = self.confirmed(r, r.youtube_files([cand("aaaaaaaaaa1")], publications=[other]))
        self.assertEqual(code, 0, out)
        self.assertEqual(([self.flags(a)["--role"] for a in out["publication_records"]], out["role_conflicts"]),
                         (["full-16x9"], []))

    def test_none_of_these_never_discards_the_full_video_put_to_the_owner_to_confirm(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("bbbbbbbbbb1", "ask", seconds=60)])
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual(code, 0, out)
        none = next(c for c in out["choices"] if c["action"] == "none-of-these")
        r.replies(none["label"])
        code, out = r.cmr("scan", "youtube", *files, "--answers", out["offer"])
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual([v["video_id"] for v in part["public"]], ["aaaaaaaaaa1"])
        self.assertEqual(r.cmr("exposure", "--fresh-for", "upload")[1]["upload"], "full-out")

    def test_a_channels_scheduled_stands_over_a_queues_private(self):
        # The owner scheduled by hand a video the queue published private: it is out, never read as not out.
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [cand("aaaaaaaaaa1", status="scheduled", publish_at="2027-01-15T15:00:00Z")],
            publications=[pub("aaaaaaaaaa1", visibility="private")]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual(([s["video_id"] for s in part["scheduled"]], part["private"]), (["aaaaaaaaaa1"], []))

    def test_an_item_whose_video_youtube_no_longer_has_puts_nothing_out(self):
        r = self.begun()
        required = {"asked": ["rrrrrrrrrr1"], "added": [], "other_channel": [], "gone": ["rrrrrrrrrr1"]}
        files = r.youtube_files([], required=required, publications=[pub("rrrrrrrrrr1")])
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual(code, 0, out)
        r.replies(next(c for c in out["choices"] if c["action"] == "video-gone")["label"])
        code, out = r.cmr("scan", "youtube", *files, "--answers", out["offer"])
        self.assertEqual(code, 0, out)
        self.assertEqual(r.records()[SCAN_KEY]["youtube"]["publications"][0]["gone"], True)
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)
        got = r.cmr("exposure", "--fresh-for", "upload")[1]
        self.assertEqual(got.get("upload"), "upload", got)

    def test_a_cancelled_items_video_is_this_releases_and_never_recorded_again(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [cand("aaaaaaaaaa1", status="private")],
            publications=[pub("aaaaaaaaaa1", state="cancelled", visibility=None)]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual(([v["video_id"] for v in part["private"]], out["publication_records"]),
                         (["aaaaaaaaaa1"], []))
        self.assertNotIn("questions", part)

    def test_a_handed_off_video_youtube_made_public_reads_public(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [cand("aaaaaaaaaa1")], publications=[pub("aaaaaaaaaa1", state="handed_off", visibility=None)]))
        self.assertEqual(code, 0, out)
        part = r.records()[SCAN_KEY]["youtube"]
        self.assertEqual(([v["video_id"] for v in part["public"]], part["scheduled"]), (["aaaaaaaaaa1"], []))

    def test_a_video_the_set_holds_that_the_list_lacks_is_asked_by_id(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")],
                                                              publications=[pub("hhhhhhhhhh1")]))
        self.assertEqual((code, out["code"]), (2, "UPLOADS_RECORDED_MISSING"), out)
        self.assertIn("--require-ids hhhhhhhhhh1", out["error"])

    def test_a_publications_file_that_is_a_refusal_ends_the_scan(self):
        r = self.begun()
        files = r.youtube_files([cand("aaaaaaaaaa1")])
        (r.dir / "publications.json").write_text(json.dumps({"success": False, "error": {"type": "X"}}))
        code, out = r.cmr("scan", "youtube", *files)
        self.assertEqual((code, out["code"], out["scan"]), (2, "PUBLICATIONS_UNREADABLE", "failed"), out)

    def test_the_shorts_the_owner_names_take_the_story_preview_and_short_roles(self):
        r = self.begun()
        cands = [cand("aaaaaaaaaa1", "short", seconds=30), cand("aaaaaaaaaa2", "short", seconds=60),
                 cand("aaaaaaaaaa3", "short", seconds=40, story=True, title="Night Bus (Story)"),
                 cand("aaaaaaaaaa4", "short", seconds=40, story=True, title="Night Bus (Story) 2")]
        files = r.youtube_files(cands, publications=[pub("ssssssssss1", "story-a", visibility="public")],
                                also=("ssssssssss1",))
        code, out = self.confirmed(r, files)
        self.assertEqual(code, 0, out)
        roles = {self.flags(a)["--platform-id"]: (self.flags(a)["--role"], self.flags(a)["--format"])
                 for a in out["publication_records"]}
        self.assertEqual(roles, {"aaaaaaaaaa1": ("preview-9x16", "short"), "aaaaaaaaaa2": ("short-9x16", "short"),
                                 "aaaaaaaaaa3": ("story-b", "short"), "aaaaaaaaaa4": ("story-a-2", "short")})

    def test_without_a_youtube_destination_nothing_is_handed_back_and_the_channel_read_stands(self):
        r = self.begun()
        r.save("destinations.json", [{"id": "f0f0f0f0-0000-4000-8000-00000000000b", "platform": "instagram",
                                      "label": "IG", "paused": False}])
        code, out = self.confirmed(r, r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual((code, out["publication_records"], out["destination_problem"]["code"]),
                         (0, [], "DESTINATION_MISSING"), out)
        self.assertIn("DESTINATION_MISSING", out["next"])
        self.assertEqual([v["video_id"] for v in r.records()[SCAN_KEY]["youtube"]["public"]], ["aaaaaaaaaa1"])
        # The claim stays the step's: the distributor's part is read in the same scan.
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)

    def test_with_several_youtube_destinations_the_one_the_set_uses_is_taken(self):
        r = self.begun()
        r.save("destinations.json", [
            {"id": "f0f0f0f0-0000-4000-8000-00000000000c", "platform": "youtube", "label": "Old", "paused": False},
            {"id": YOUTUBE_DESTINATION, "platform": "youtube", "label": "Channel", "paused": True}])
        files = r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2", "short", seconds=60)],
                                publications=[pub("ssssssssss1", "story-a")], also=("ssssssssss1",))
        code, out = self.confirmed(r, files)
        self.assertEqual(code, 0, out)
        self.assertEqual({self.flags(a)["--destination-id"] for a in out["publication_records"]},
                         {YOUTUBE_DESTINATION})
        r.save("destinations.json", [{**d, "id": d["id"].replace("0000-4", "1111-4")} for d in
                                     r.load("destinations.json", [])])
        code, out = r.cmr("scan", "youtube", *files, "--dry-run")
        self.assertEqual((code, out["destination_problem"]["code"]), (0, "DESTINATION_AMBIGUOUS"), out)

    def test_the_destination_is_read_only_when_something_is_handed_back(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1"), cand("aaaaaaaaaa2")]))
        self.assertEqual(code, 0, out)
        self.assertEqual(r.load_lines("destinations-calls.jsonl"), [])

    def test_the_refresh_recipes_memory_is_not_read(self):
        # A refresh is reached through its publication set; no record of its gives a video to anything.
        r = self.begun()
        r.drop_read("Refresh Music Release")
        code, out = r.cmr("scan", "youtube", *r.youtube_files([cand("aaaaaaaaaa1")]))
        self.assertEqual(code, 0, out)
        self.assertNotIn(REFRESH, [q[0] for q in r.load_lines("queries.jsonl")])

    def test_a_full_video_out_in_the_publications_keeps_the_release_out_with_no_publish_record(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [cand("aaaaaaaaaa1", "ask", seconds=150, fmt="short")], publications=[pub("aaaaaaaaaa1")]))
        self.assertEqual(code, 0, out)
        self.assertFalse(any(k.startswith("publish:") for k in r.records()))
        code, out = r.cmr("exposure", "--fresh-for", "upload")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["out"], out["upload"]), (True, "full-out"))

    def test_an_item_the_worker_is_acting_on_is_never_read_as_not_out(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.youtube_files(
            [], publications=[pub(None, state="acting", visibility=None)]))
        self.assertEqual(code, 0, out)
        r.put(SCAN_KEY, {**r.records()[SCAN_KEY], "distrokid": {
            "state": "absent", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["night", "bus"]}})
        code, out = r.cmr("exposure")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["out"], "not verified")
        self.assertEqual([u["role"] for u in out["uncertain"]], ["full-16x9"])

    def test_the_story_and_publish_plans_are_retired(self):
        r = self.scan_run()
        for command in ("story-plan", "publish-plan"):
            code, out = r.cmr(command, "--profile-template-id", PROFILE_TEMPLATE)
            self.assertEqual((code, out["code"]), (2, "USAGE"), out)


if __name__ == "__main__":
    unittest.main()
