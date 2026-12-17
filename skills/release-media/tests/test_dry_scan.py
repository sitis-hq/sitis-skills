"""`scripts/dry_scan.py`: every release of a project read once, read-only, against the box's own facts.

Why these tests. The dry scan checks the matches and DistroKid's wording before 227 goes live; it ships
with the skill, so the step that runs it on the box has it at the pinned commit (review 3, M5). It must
show the matches even while the list is not proven whole (M4); take a lone clean entry as the song's
listing as the scan does (H6); read only the claims that name a video (H4); and compare each instance's
name with Task 1's title, the title a release is read under (H5). Its own check against the box's records
must not raise differences the records do not hold: a stage row names no upload, and an older song key
drops a title's apostrophes (both raised by the dry scan of 2026-12-09).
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

from test_distrokid import A1, A2, ARTIST, COLLAPSED, EXPANDED, live_row, row  # noqa: E402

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
        (self.dir / "channels.json").write_text(json.dumps({"channels": [{"channel_id": CHANNEL, "videos": 0}]}))
        (self.dir / "uploads.json").write_text(json.dumps({"channel_id": CHANNEL, "items": [], "videos": [],
                                                           "truncated": False}))
        self.publications([])
        self.destinations([{"id": "d", "platform": "youtube", "label": "Channel", "paused": False}])
        self.releases([{"spec": S1, "instance_name": "Night Bus", "task_one_title": "Night Bus", "audio_seconds": 200,
                        "release": None},
                       {"spec": S2, "instance_name": "Glass Harbor", "task_one_title": "Paper Moon",
                        "audio_seconds": 200, "release": None}])

    def publications(self, items: list) -> None:
        """The dry-scan step's unfiltered `list-publications` answer: its own and the recipes it reads."""
        (self.dir / "publications.json").write_text(json.dumps({"success": True, "data": {"publications": items}}))

    def destinations(self, items: list) -> None:
        (self.dir / "destinations.json").write_text(json.dumps({"success": True, "data": {"destinations": items}}))

    def releases(self, items: list) -> None:
        """Rows as the step writes them; a test that leaves the subgenre out means a release without one."""
        (self.dir / "releases.json").write_text(json.dumps([{"subgenre": None, **r} for r in items]))

    def scan(self, page: dict, *extra: str, publications: bool = True, refused: bool = False) -> dict:
        (self.dir / "p1.json").write_text(json.dumps(page))
        argv = [sys.executable, str(SKILL / "scripts" / "dry_scan.py"), "--releases", "releases.json",
                "--channels", "channels.json", "--uploads", "uploads.json",
                *(["--publications-file", "publications.json"] if publications else []),
                "--destinations-file", "destinations.json", "--records-dir", "records",
                "--mix-stated", "0", "--profile-channel", CHANNEL, "--list-page", "p1.json", "--artist", ARTIST,
                "--records-py", str(RECORDS_PY), "--out", "report.json", *extra]
        p = subprocess.run(argv, cwd=self.dir, capture_output=True, text=True, timeout=120,
                           env={**os.environ, "STUB_STATE": str(self.dir / "state")})
        if refused or not publications:
            return {"exit": p.returncode, "stderr": p.stderr}
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        return json.loads((self.dir / "report.json").read_text())

    def page(self, toggle_text: str | None, rows: list | None = None) -> dict:
        return {"url": "https://distrokid.com/mymusic/", "status": 200, "has_next": False,
                "text": f"My Music\n{ARTIST}\nSign out", "toggle_text": toggle_text,
                "rows": rows if rows is not None else [row(A1, "Night Bus"), row(A2, "Paper Moon")]}

    def records(self, name: str, items: list) -> None:
        (self.dir / "records" / f"{name}.json").write_text(json.dumps(items))

    def by_spec(self, report: dict) -> dict:
        return {r["spec"]: r for r in report["releases"]}

    # The fourth pass: the agent filled an `audio_approved_at` for some releases and not others between runs,
    # so the unmatched uploads "nearby" a release drifted. The dry scan centres them as the real scan does:
    # on the release record's date, else its `held_at`, else the day the pages were read (`--today`);
    # no field the agent fills moves it (the song's asset records, the real scan's third source, are not
    # read by the dry scan).
    def test_nearby_uploads_centre_on_the_records_date_else_the_day_of_the_read(self):
        def video(vid: str, at: str) -> dict:
            return {"video_id": vid, "title": f"Other song {vid}", "published_at": at, "privacy": "public",
                    "duration_s": 180}
        videos = [video("OLDVIDEO001", "2025-03-02T10:00:00Z"), video("NEWVIDEO001", "2026-12-01T10:00:00Z")]
        (self.dir / "channels.json").write_text(json.dumps({"channels": [{"channel_id": CHANNEL, "videos": 2}]}))
        (self.dir / "uploads.json").write_text(json.dumps({"channel_id": CHANNEL, "items": videos, "videos": videos,
                                                           "truncated": False}))
        cases = {"no record, an agent's approval date": (None, ["NEWVIDEO001"]),
                 "no record, a day of the read long past": (None, ["OLDVIDEO001"], "2025-03-04"),
                 "a record with a date": ({"date": "2025-03-05", "title": "Night Bus"}, ["OLDVIDEO001"]),
                 "a record held, without a date": ({"held_at": "2025-03-01T00:00:00Z", "title": "Night Bus"},
                                                   ["OLDVIDEO001"])}
        # Without a record the agent's date points away from the day of the read, so following it would
        # fail; with a record the record's own date or hold decides whatever the agent filled.
        AGENT_DATES = {False: "2025-03-01T00:00:00+00:00", True: "2026-12-01T00:00:00+00:00"}
        for name, (release, want, *day) in cases.items():
            with self.subTest(name):
                self.releases([{"spec": S1, "instance_name": "Night Bus", "task_one_title": "Night Bus",
                                "audio_seconds": 200, "release": release,
                                "audio_approved_at": AGENT_DATES[bool(day)]}])
                read_on = day[0] if day else "2026-12-10"
                got = self.by_spec(self.scan(self.page("Show fewer releases"), "--today", read_on))[S1]
                self.assertEqual(got["youtube"]["nearby_unmatched"], want)

    # The go-live dry scan answered "upload" for six released songs whose recorded full videos, two to three
    # minutes long and titled with the subgenre, it had read as Shorts; nothing in the report flagged it.
    def test_a_short_songs_recorded_full_video_is_out_and_its_subgenre_is_given_to_the_matcher(self):
        vid, title = "aaaaaaaaaa1", f"{ARTIST} – Night Bus (Official Music Video) Melodic Trap"
        video = {"video_id": vid, "title": title, "privacy": "public", "published_at": "2026-10-10T14:00:00Z",
                 "duration_s": 150}
        (self.dir / "channels.json").write_text(json.dumps({"channels": [{"channel_id": CHANNEL, "videos": 1}]}))
        (self.dir / "uploads.json").write_text(json.dumps({"channel_id": CHANNEL, "items": [video], "videos": [video],
                                                           "truncated": False}))
        self.records("publish", [{"key": f"publish:{vid}", "data": {"v": 1, "video_id": vid, "release": S1,
                                                                    "format": "long", "title": title,
                                                                    "published_at": "2026-10-10T14:00:00Z"}}])
        (self.dir / "state" / "match.json").write_text(json.dumps({"candidates": [{
            "video_id": vid, "title": title, "duration_s": 150, "class": "ask", "status": "public",
            "published_at": "2026-10-10T14:00:00Z", "story": False, "recorded": f"publish:{vid}",
            "format": "long", "format_from": "record"}]}))
        self.releases([{"spec": S1, "instance_name": "Night Bus", "task_one_title": "Night Bus", "audio_seconds": 149.2,
                        "subgenre": "Melodic Trap", "release": None}])
        report = self.scan(self.page(EXPANDED))
        row = self.by_spec(report)[S1]
        self.assertEqual(row["fresh_for"]["upload"], "full-out")
        self.assertEqual(report["box_fact_diffs"], [])
        argv = json.loads((self.dir / "state" / "match-calls.jsonl").read_text().splitlines()[-1])["argv"]
        self.assertEqual(argv[argv.index("--ignore") + 1], "Melodic Trap")

    def short_song(self, fmt: str, *, recorded: bool = True, drop_format: bool = False) -> dict:
        vid, title = "aaaaaaaaaa1", f"{ARTIST} – Night Bus (Official Music Video) Melodic Trap"
        video = {"video_id": vid, "title": title, "privacy": "public", "published_at": "2026-10-10T14:00:00Z",
                 "duration_s": 150}
        (self.dir / "channels.json").write_text(json.dumps({"channels": [{"channel_id": CHANNEL, "videos": 1}]}))
        (self.dir / "uploads.json").write_text(json.dumps({"channel_id": CHANNEL, "items": [video], "videos": [video],
                                                           "truncated": False}))
        if recorded:
            self.records("publish", [{"key": f"publish:{vid}", "data": {"v": 1, "video_id": vid, "release": S1,
                                                                        "format": "long", "title": title}}])
        c = {"video_id": vid, "title": title, "duration_s": 150, "class": "ask", "status": "public",
             "published_at": "2026-10-10T14:00:00Z", "story": False, "recorded": f"publish:{vid}" if recorded else None,
             "format": fmt, "format_from": "length"}
        if drop_format:
            del c["format"]
        (self.dir / "state" / "match.json").write_text(json.dumps({"candidates": [c]}))
        self.releases([{"spec": S1, "instance_name": "Night Bus", "task_one_title": "Night Bus", "audio_seconds": 149.2,
                        "release": None}])
        return self.scan(self.page(EXPANDED))

    def test_a_recorded_full_video_the_scan_reads_as_a_short_is_a_box_fact_diff(self):
        # What the go-live dry scan missed: the record says the release's full video, the scan says Short.
        report = self.short_song("short")
        self.assertEqual([d["what"] for d in report["box_fact_diffs"]],
                         ["the scan reads a recorded full video as a Short"])
        self.assertEqual(self.short_song("long")["box_fact_diffs"], [])

    def test_a_refused_match_is_that_rows_error_not_the_whole_dry_scans(self):
        row = self.by_spec(self.short_song("long", drop_format=True))[S1]
        self.assertEqual(row["youtube"]["error"], "MATCH_FAILED")

    # No run writes a `publish:` record any more (ADR-689): the dry scan reads what went out from the
    # publications its step reaches, as the real scan does, and gives them to every match.
    def test_the_publications_are_given_to_every_match_and_decide_what_is_out(self):
        vid = "aaaaaaaaaa1"
        video = {"video_id": vid, "title": "Night Bus", "privacy": "public", "published_at": "2026-10-10T14:00:00Z",
                 "duration_s": 199}
        (self.dir / "channels.json").write_text(json.dumps({"channels": [{"channel_id": CHANNEL, "videos": 1}]}))
        (self.dir / "uploads.json").write_text(json.dumps({"channel_id": CHANNEL, "items": [video], "videos": [video],
                                                           "truncated": False}))
        self.publications([{"id": "p1", "setKey": f"release:{S1}", "destinationId": "d", "role": "full-16x9",
                            "state": "published", "visibility": "public", "metadata": {"title": "Night Bus"},
                            "source": {"idea": None, "plan": None, "format": "long"},
                            "platformRef": {"id": vid, "url": None}}])
        (self.dir / "state" / "match.json").write_text(json.dumps({"candidates": [{
            "video_id": vid, "title": "Night Bus", "duration_s": 199, "class": "full", "status": "public",
            "published_at": "2026-10-10T14:00:00Z", "story": False, "recorded": None, "format": "long",
            "format_from": "length"}]}))
        report = self.scan(self.page(EXPANDED))
        # Each release's match is given what a scan of it reaches: its own set, never a sibling release's.
        calls = [json.loads(x) for x in (self.dir / "state" / "match-calls.jsonl").read_text().splitlines()]
        given = {c["argv"][c["argv"].index("--release") + 1]: c["publications"] for c in calls}
        self.assertEqual(given, {S1: [f"release:{S1}"], S2: []})
        rows = self.by_spec(report)
        self.assertEqual((rows[S1]["fresh_for"]["upload"], rows[S1]["youtube"]["would_record"]), ("full-out", []))
        self.assertEqual(rows[S1]["youtube"]["public"], [vid])

    def lone_full(self, publications: list) -> dict:
        """S1's one public full video, held by no set, beside the given items of S1's set."""
        vid = "aaaaaaaaaa1"
        video = {"video_id": vid, "title": "Night Bus", "privacy": "public", "published_at": "2026-10-10T14:00:00Z",
                 "duration_s": 199}
        (self.dir / "channels.json").write_text(json.dumps({"channels": [{"channel_id": CHANNEL, "videos": 1}]}))
        (self.dir / "uploads.json").write_text(json.dumps({"channel_id": CHANNEL, "items": [video], "videos": [video],
                                                           "truncated": False}))
        self.publications(publications)
        (self.dir / "state" / "match.json").write_text(json.dumps({"candidates": [{
            "video_id": vid, "title": "Night Bus", "duration_s": 199, "class": "full", "status": "public",
            "published_at": "2026-10-10T14:00:00Z", "story": False, "recorded": None, "publication": None,
            "format": "long", "format_from": "length"}]}))
        return self.by_spec(self.scan(self.page(EXPANDED)))[S1]["youtube"]

    # The real scan records nothing without a press: the lone public full video is recorded once the owner
    # confirms it, so that is what the dry scan reports it would record, with the role it would take.
    def test_the_lone_full_video_is_reported_as_recorded_once_confirmed(self):
        yt = self.lone_full([])
        self.assertEqual(yt["would_confirm"], ["aaaaaaaaaa1"])
        self.assertEqual(yt["would_record"], [{"video_id": "aaaaaaaaaa1", "role": "full-16x9", "format": "long",
                                               "once": "confirmed"}])
        self.assertEqual(yt["role_conflicts"], [])

    def test_a_role_an_item_not_yet_out_holds_is_reported_as_the_real_scans_conflict(self):
        yt = self.lone_full([{"id": "p1", "setKey": f"release:{S1}", "destinationId": "d", "role": "full-16x9",
                              "state": "approved", "source": {"format": "long"}, "platformRef": None}])
        self.assertEqual(yt["would_record"], [])
        self.assertEqual(yt["role_conflicts"], [{"video_id": "aaaaaaaaaa1", "role": "full-16x9", "item": "p1",
                                                 "state": "approved", "once": "confirmed"}])

    def test_roles_are_counted_at_the_youtube_destination_the_real_scan_picks(self):
        waiting = {"id": "p1", "setKey": f"release:{S1}", "destinationId": "ig", "role": "full-16x9",
                   "state": "approved", "source": {"format": "long"}, "platformRef": None}
        self.destinations([{"id": "d", "platform": "youtube", "label": "Channel", "paused": False},
                           {"id": "ig", "platform": "instagram", "label": "IG", "paused": False}])
        yt = self.lone_full([waiting])
        self.assertEqual((yt["would_record"][0]["role"], yt["role_conflicts"]), ("full-16x9", []))
        self.destinations([])
        yt = self.lone_full([waiting])
        self.assertEqual((yt["would_record"], yt["destination_problem"]["code"]), ([], "DESTINATION_MISSING"))

    # The real scan gives the matcher the release's subgenre to ignore; a row that leaves it out would be
    # matched differently, so the dry scan refuses it rather than read it as "no subgenre".
    def test_a_release_row_without_its_subgenre_is_refused(self):
        (self.dir / "releases.json").write_text(json.dumps([{"spec": S1, "instance_name": "Night Bus",
                                                             "task_one_title": "Night Bus", "audio_seconds": 200,
                                                             "release": None}]))
        got = self.scan(self.page(EXPANDED), refused=True)
        self.assertNotEqual(got["exit"], 0)
        self.assertIn("subgenre", got["stderr"])

    def test_a_subgenre_without_words_is_not_given_to_the_matcher_as_the_real_scan_does_not(self):
        self.releases([{"spec": S1, "instance_name": "Night Bus", "task_one_title": "Night Bus",
                        "audio_seconds": 200, "subgenre": " – ", "release": None}])
        self.scan(self.page(EXPANDED))
        argv = json.loads((self.dir / "state" / "match-calls.jsonl").read_text().splitlines()[-1])["argv"]
        self.assertNotIn("--ignore", argv)

    def test_without_the_publications_it_stops(self):
        got = self.scan(self.page(EXPANDED), publications=False)
        self.assertNotEqual(got["exit"], 0)
        self.assertIn("--publications-file", got["stderr"])

    def test_it_ships_with_the_skill(self):
        self.assertTrue((SKILL / "scripts" / "dry_scan.py").is_file())

    def test_matches_are_shown_even_when_the_list_is_not_proven_whole(self):
        rows = self.by_spec(self.scan(self.page(COLLAPSED)))
        m = rows[S1]["distrokid_match"]
        self.assertEqual((m["result"], m["candidates"], m["list_whole"]), ("listed", [A1], False))

    def test_a_lone_clean_entry_needs_its_release_page_whether_or_not_the_list_is_whole(self):
        rows = self.by_spec(self.scan(self.page(COLLAPSED)))
        self.assertEqual(rows[S1]["release_page_needed"], A1)
        self.assertNotEqual(rows[S1]["distrokid"]["state"], "absent")

    def test_only_the_claims_that_name_a_video_are_read(self):
        report = self.scan(self.page(EXPANDED))
        self.assertEqual(report["records"]["own"], 1)  # the one upload claim

    def test_the_instance_name_is_checked_against_task_ones_title(self):
        report = self.scan(self.page(EXPANDED))
        rows = self.by_spec(report)
        self.assertTrue(rows[S1]["title"]["agree"])
        self.assertFalse(rows[S2]["title"]["agree"])
        self.assertEqual([d["spec"] for d in report["title_diffs"]], [S2])
        self.assertEqual(rows[S2]["title"]["read_under"], "Paper Moon")  # Task 1's, as a real scan asks to

    def test_without_task_ones_title_or_a_record_a_renamed_instances_name_is_the_title(self):
        self.releases([{"spec": S1, "instance_name": "Night Bus", "task_one_title": None, "audio_seconds": 200,
                        "release": None},
                       {"spec": S2, "instance_name": "Create Music Release · 12/10/2026", "task_one_title": None,
                        "audio_seconds": 200, "release": None}])
        report = self.scan(self.page(EXPANDED), "--recipe-name", "Create Music Release")
        rows = self.by_spec(report)
        self.assertEqual((rows[S1]["title"]["agree"], rows[S1]["title"]["read_under"]), (True, "Night Bus"))
        self.assertFalse(rows[S2]["title"]["agree"])  # still the name the platform gave
        self.assertEqual([d["spec"] for d in report["title_diffs"]], [S2])
        # Without the recipe's name no name can be told from a default, so none is taken.
        report = self.scan(self.page(EXPANDED))
        self.assertEqual(sorted(d["spec"] for d in report["title_diffs"]), sorted([S1, S2]))

    def test_a_name_nothing_is_found_under_is_a_title_question_never_absent(self):
        self.releases([{"spec": S1, "instance_name": "Glass Harbor", "task_one_title": None, "audio_seconds": 200,
                        "release": None}])
        report = self.scan(self.page(EXPANDED), "--recipe-name", "Create Music Release")
        row = self.by_spec(report)[S1]
        self.assertFalse(row["title"]["agree"])
        self.assertEqual([d["spec"] for d in report["title_diffs"]], [S1])
        self.assertNotEqual(row["distrokid"]["state"], "absent")
        self.assertNotIn("not_out_rests_on_absent", row)
        self.assertNotEqual(row["fresh_for"]["submit"], "submit")

    def test_an_expanded_live_list_is_whole_and_its_rows_match(self):
        report = self.scan(self.page(EXPANDED, [live_row(A1, "Night Bus"), live_row(A2, "Paper Moon")]))
        self.assertEqual((report["listing"]["verified"], report["listing"]["toggle_text"]), (True, EXPANDED))
        m = self.by_spec(report)[S1]["distrokid_match"]
        self.assertEqual((m["result"], m["candidates"], m["list_whole"]), ("listed", [A1], True))

    def test_a_stage_row_names_no_upload(self):
        # `youtube:<Spec id>:state` holds a release's stage and dates, never a video: it is no upload row.
        self.records("youtube", [{"key": f"youtube:{S1}:state", "data": {"stage": "awaiting-approval"}}])
        report = self.scan(self.page(EXPANDED))
        self.assertEqual([d for d in report["box_fact_diffs"] if "youtube" in d["what"]], [])

    def test_an_older_song_key_without_its_apostrophe_is_the_songs(self):
        # `publish:distrokid:dont-stop` is "Don't Stop": the older runs dropped the apostrophe.
        self.releases([{"spec": S1, "instance_name": "Don't Stop", "task_one_title": "Don't Stop",
                        "audio_seconds": 200, "release": None}])
        self.records("publish", [{"key": "publish:distrokid:dont-stop",
                                  "data": {"release_saturday": "2026-10-24", "status": "published"}}])
        report = self.scan(self.page(EXPANDED, [row(A1, "Don't Stop")]))
        self.assertEqual([d for d in report["box_fact_diffs"] if "carry" in d["what"]], [])
        self.assertEqual([d.get("spec") for d in report["box_fact_diffs"] if d.get("song") == "dont-stop"], [S1])


if __name__ == "__main__":
    unittest.main()
