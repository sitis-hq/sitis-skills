"""`cmr.py scan`: what is already out, read from the publishing queue and the distributor, and "Ensure the release".

Why these tests. A release made before the records was public on the channel and released through the
distributor with no record of either, and two readings in a row concluded "not out" from the missing
records. What is out on YouTube, Instagram and Facebook is now the publishing queue's alone (`scan
publications`): the channel is never listed or matched, since a title and a length only guess the song,
and an old release's posts come from the owner's links (test_links.py). On the distributor whatever the
read cannot decide (two entries, another artist) goes to the owner, and only a press found in the chat
answers it. One scanner runs per release, and each part is written on the version it read. The release
date is the distributor's: it overwrites a held or committed date and the old one goes to `moves`; no
date is proposed while the distributor is unread.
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
RECORDS_PY = str(FIX / "youtube-records" / "scripts" / "records.py")  # the publications reader's stand-in
OTHER_SPEC = "66666666-0000-4000-8000-000000000066"
SCAN_KEY = f"publish-scan:{SPEC}"
EARLIER = "2026-02-27T15:00:00Z"
CHAT = "22222222-2222-4222-8222-222222222222"  # this step's chat (current-task.md)
OTHER_CHAT = "22222222-2222-4222-8222-000000000077"  # another step's chat
OTHER_RUN = "77777777-7777-4777-8777-777777777777"
YOUTUBE_DESTINATION = "d0d0d0d0-0000-4000-8000-00000000000a"  # the fake list-destinations' YouTube
INSTAGRAM_DESTINATION = "d0d0d0d0-0000-4000-8000-00000000000b"
FACEBOOK_DESTINATION = "d0d0d0d0-0000-4000-8000-00000000000c"
META_DESTINATIONS = [{"id": YOUTUBE_DESTINATION, "platform": "youtube", "label": "Channel", "paused": True},
                     {"id": INSTAGRAM_DESTINATION, "platform": "instagram", "label": "Account", "paused": True},
                     {"id": FACEBOOK_DESTINATION, "platform": "facebook_page", "label": "Page", "paused": True}]


def pub(vid: str | None, role: str = "full-16x9", state: str = "published", *, visibility: str | None = "public",
        set_key: str = f"release:{SPEC}", fmt: str | None = None, destination: str = YOUTUBE_DESTINATION,
        needs_owner: str | None = None) -> dict:
    """One item of a `list-publications` answer, as the worker gives it; `vid` is its platform id once out.
    A queued item (`visibility` set) carries its texts; a recorded one (`visibility=None`) none."""
    return {"id": f"p-{role}-{vid}-{destination[-1]}", "setKey": set_key, "destinationId": destination,
            "role": role, "state": state, "fromThisStep": False, "follows": None,
            "source": {"idea": None, "plan": None, "format": fmt},
            "metadata": {"title": "Night Bus"} if visibility else None, "links": [], "timing": None,
            "timeBinding": None, "assetRefs": None, "review": None,
            "needsOwner": {"reason": needs_owner} if needs_owner else None,
            "platformRef": {"id": vid, "url": f"https://youtu.be/{vid}"} if vid else None,
            "visibility": visibility, "cancelReason": None, "proposedAt": EARLIER}


class ScanRun(Run):
    """A run of a step that reads both parts, with the channel's profile and the release record."""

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

    def publications_files(self, publications: list[dict] | None = None) -> list[str]:
        """The run's unfiltered `list-publications` answer, saved whole, and the flags that hand it over."""
        (self.dir / "publications.json").write_text(json.dumps(
            {"success": True, "command": "list-publications", "data": {"publications": publications or []}}))
        return ["--profile-template-id", PROFILE_TEMPLATE, "--publications-file", "publications.json",
                "--records-py", RECORDS_PY]

    def scan_publications(self, publications: list[dict] | None = None, *extra: str) -> tuple[int, dict]:
        return self.cmr("scan", "publications", *self.publications_files(publications), *extra)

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
        code, out = r.scan_publications()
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


class Queue(ScanCase):
    """YouTube's part, and Instagram's and Facebook's with it, from the publishing queue alone (the owner,
    2026-12-24; ADR-897, ADR-1099): the channel is never listed, its uploads never matched or shown, and no
    lookalike or nearby upload is kept. What this release has out is what its own set holds, as the worker
    settled it or as the owner's link recorded it; another set the run reaches never gives it a post."""

    def distrokid_absent(self, r: ScanRun) -> None:
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual(code, 0, out)

    def test_scan_end_after_scan_publications_commits_and_exposure_answers_in_every_step_that_reads_youtube(self):
        for step in ("Create cover images", "Create music story shorts", "Propose the release's posts"):
            with self.subTest(step=step):
                r = self.begun(title=step)
                self.distrokid_absent(r)
                code, out = r.scan_publications(None, "--not-a-reissue")
                self.assertEqual(code, 0, out)
                part = r.records()[SCAN_KEY]["youtube"]
                self.assertEqual((part["verified"], part["publications"], part["title_tokens"]),
                                 (True, [], ["night", "bus"]))
                code, out = r.cmr("scan", "end")
                self.assertEqual((code, out["scan"]), (0, "committed"), out)
                code, out = r.cmr("exposure", "--fresh-for", "upload")
                self.assertEqual((code, out["out"], out["upload"]), (0, False, "upload"), out)
                code, out = r.cmr("exposure", "--fresh-for", "story-shorts")
                self.assertEqual(code, 0, out)

    def test_a_step_that_reads_youtube_finds_the_queues_part_missing_after_a_distributor_only_scan(self):
        r = self.scan_run(title="Propose the release's posts")
        r.put(SCAN_KEY, {"v": 1, "generation": 1, "distrokid": {
            "state": "absent", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["night", "bus"]}})
        r.save("intents.json", {f"scan:{SPEC}:2": {"status": "claimed", "claimingTaskId": "another-step"}})
        r.save("intent-flips.json", {f"scan:{SPEC}:2": 1})
        code, out = r.cmr("scan", "begin", "--wait", "30", "--poll", "0")
        self.assertEqual((code, out["parts_missing"]), (0, ["youtube"]), out)
        # A part an older scan wrote from the channel's uploads is no read of the queue: missing too.
        r.put(SCAN_KEY, {**r.records()[SCAN_KEY], "youtube": {
            "verified": True, "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["night", "bus"],
            "public": [], "scheduled": [], "private": [], "publications": []}})
        r.save("intents.json", {f"scan:{SPEC}:2": {"status": "committed"},
                                f"scan:{SPEC}:3": {"status": "claimed", "claimingTaskId": "another-step"}})
        r.save("intent-flips.json", {f"scan:{SPEC}:3": 1})
        code, out = r.cmr("scan", "begin", "--wait", "30", "--poll", "0")
        self.assertEqual((code, out.get("parts_missing")), (0, ["youtube"]), out)
        self.assertIs(out["exposure"]["verified"]["youtube"], False)

    def test_the_channels_scan_and_its_files_are_gone(self):
        r = self.begun()
        code, out = r.cmr("scan", "youtube", *r.publications_files())
        self.assertEqual((code, out["code"]), (2, "USAGE"), out)
        for flag in ("--uploads-file", "--channels-file"):
            code, out = r.cmr("scan", "publications", *r.publications_files(), flag, "uploads.json")
            self.assertEqual((code, out["code"]), (2, "USAGE"), out)
        self.assertEqual(r.load("intents.json", {})[f"scan:{SPEC}:1"]["status"], "claimed")

    def test_the_queues_answer_is_needed_and_read_by_youtube_records(self):
        r = self.begun()
        files = r.publications_files()
        at = files.index("--publications-file")
        code, out = r.cmr("scan", "publications", *files[:at], *files[at + 2:])
        self.assertEqual((code, out["code"]), (2, "USAGE"), out)
        code, out = r.scan_publications()
        self.assertEqual(code, 0, out)
        self.assertEqual(len(r.load_lines("publications-calls.jsonl")), 1)
        # Nothing of the channel is read: no matcher, no uploads.
        self.assertEqual(r.load_lines("match-calls.jsonl"), [])
        for key in ("public", "scheduled", "private", "unknown", "lookalikes", "nearby_unmatched", "uploads_read"):
            self.assertNotIn(key, r.records()[SCAN_KEY]["youtube"])

    def test_the_part_holds_this_releases_set_only_with_each_items_platform(self):
        r = self.begun()
        r.save("destinations.json", META_DESTINATIONS)
        code, out = r.scan_publications([
            pub("aaaaaaaaaa1", visibility="public"),
            pub("r1", "short-9x16", destination=INSTAGRAM_DESTINATION),
            pub("eeeeeeeeee5", "mix-long", set_key=f"mix:{OTHER_SPEC}"),
            pub("ffffffffff6", "full-16x9", set_key=f"release:{OTHER_SPEC}")])
        self.assertEqual(code, 0, out)
        got = {(f["video_id"], f["role"], f["platform"]) for f in r.records()[SCAN_KEY]["youtube"]["publications"]}
        self.assertEqual(got, {("aaaaaaaaaa1", "full-16x9", "youtube"), ("r1", "short-9x16", "instagram")})

    def test_where_each_item_is_decides_what_is_out(self):
        cases = {
            "published public": ([pub("aaaaaaaaaa1")], True, "full-out"),
            "handed off: scheduled": ([pub("aaaaaaaaaa1", state="handed_off")], True, "full-out"),
            # Held for the owner after the platform took it: on the platform, its visibility unread.
            "held after its hand-off": ([pub("aaaaaaaaaa1", state="needs_owner", needs_owner="read_back_defect")],
                                        True, "full-out"),
            "published private": ([pub("aaaaaaaaaa1", visibility="private")], False, "upload"),
            "proposed": ([pub(None, state="proposed")], False, "upload"),
            "rejected": ([pub(None, state="rejected")], False, "upload"),
            "a Short alone": ([pub("aaaaaaaaaa2", "short-9x16")], True, "upload"),
            "a Reel alone": ([pub("r1", "short-9x16", destination=INSTAGRAM_DESTINATION)], True, "upload"),
        }
        for name, (items, out_, upload) in cases.items():
            with self.subTest(name):
                r = self.begun()
                r.save("destinations.json", META_DESTINATIONS)
                self.distrokid_absent(r)
                code, out = r.scan_publications(items, "--not-a-reissue")
                self.assertEqual(code, 0, out)
                code, out = r.cmr("exposure", "--fresh-for", "upload")
                self.assertEqual((code, out["out"], out["upload"]), (0, out_, upload), out)

    def test_an_item_the_worker_is_acting_on_or_whose_outcome_is_unknown_is_never_read_as_not_out(self):
        for item in (pub(None, state="acting", visibility=None),
                     pub("aaaaaaaaaa1", state="needs_owner", visibility=None, needs_owner="outcome_unknown")):
            with self.subTest(state=item["state"]):
                r = self.begun()
                self.distrokid_absent(r)
                self.assertEqual(r.scan_publications([item])[0], 0)
                code, out = r.cmr("exposure")
                self.assertEqual((code, out["out"], [u["role"] for u in out["uncertain"]]),
                                 (0, "not verified", ["full-16x9"]), out)

    def test_a_scheduled_run_reads_the_queue_and_asks_nothing(self):
        r = self.scan_run(who="schedule")
        self.assertEqual(r.cmr("scan", "begin")[0], 0)
        self.distrokid_absent(r)
        code, out = r.scan_publications([pub("aaaaaaaaaa1")])
        self.assertEqual((code, out["links"], r.messages()), (0, None, []), out)
        self.assertTrue(r.records()[SCAN_KEY]["youtube"]["verified"])

    def test_a_dry_run_reads_and_writes_nothing(self):
        r = self.scan_run()
        r.held(date="2026-01-09", status="committed")
        code, out = r.scan_publications([pub("aaaaaaaaaa1", state="verified", visibility=None)], "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["dry_run"], [f["video_id"] for f in out["youtube"]["publications"]]),
                         (True, ["aaaaaaaaaa1"]))
        self.assertNotIn(SCAN_KEY, r.records())
        self.assertEqual(r.messages(), [])

    def test_a_scanner_taken_over_mid_read_sends_no_question(self):
        r = self.begun()
        r.held(date="2026-01-09", status="committed")
        rec = r.records()[SCAN_KEY]
        r.save("hooks.json", {"get-spec-context": {SCAN_KEY: {
            **rec, "claim": {**rec["claim"], "run_id": OTHER_RUN, "chat_id": OTHER_CHAT}}}})
        code, out = r.scan_publications()
        self.assertEqual((code, out.get("code")), (2, "SCAN_NOT_CLAIMED"), out)
        self.assertEqual(r.messages(), [])

    def test_the_story_and_publish_plans_are_retired(self):
        r = self.scan_run()
        for command in ("story-plan", "publish-plan"):
            code, out = r.cmr(command, "--profile-template-id", PROFILE_TEMPLATE)
            self.assertEqual((code, out["code"]), (2, "USAGE"), out)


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
                code, out = r.scan_publications()
                self.assertEqual((code, out.get("code")), (2, "TITLE_UNCONFIRMED"), out)

    def test_a_renamed_recipes_old_name_is_asked(self):
        r = self.unrecorded("Create Music Release", None)
        r.save("templates.json", [{"specTemplateId": "elsewhere", "name": "Music Release v2"}])
        code, out = r.cmr("scan", "distrokid", *r.distrokid_files([page([row(A2, "Paper Moon")])]))
        self.assertEqual((code, out["code"]), (2, "TITLE_UNCONFIRMED"), out)

    def test_a_name_the_song_was_found_under_on_distrokid_reads_the_queue_as_it_is(self):
        # The distributor listed the song under the name: the title is bound, and a set without a post is
        # a set without one.
        r = self.unrecorded("Glass Harbor", None)
        r.put(SCAN_KEY, {**r.records()[SCAN_KEY], "distrokid": {
            "state": "live", "as_of": "9999-01-01T00:00:00.000Z", "title_tokens": ["glass", "harbor"],
            "albumuuid": A1}})
        code, out = r.scan_publications()
        self.assertEqual(code, 0, out)

    def test_an_item_of_the_releases_set_binds_a_name_that_is_only_a_candidate(self):
        # The queue holds this instance's set: what it holds is the song's, whatever the name.
        r = self.unrecorded("Glass Harbor", None)
        code, out = r.scan_publications([pub(None, "full-16x9", state="proposed")])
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

    def test_the_queues_part_records_the_title_it_was_read_under(self):
        r = self.begun()
        code, out = r.scan_publications()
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
if __name__ == "__main__":
    unittest.main()
