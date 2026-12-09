"""Reading the distributor's two pages: My Music, and one release's page.

Why these tests. A failed read looked like "not found": a signed-out page, an error page or a list cut
short has no song on it either, and the earlier reading took that as "never submitted". So "not listed"
needs proof that the account was signed in and the list was whole, and every other page is "not
verified" with its reason. An entry that differs from the song by artist, credit or version, or two
entries that could be it, are asked, never taken. The page texts are synthetic: the dry scan confirms
the live wording before any write is switched on.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from release_media import distrokid  # noqa: E402

ARTIST = "Test Artist"
TODAY = "2026-12-09"
A1, A2, A3 = ("A1A1A1A1-0000-4000-8000-000000000001", "A2A2A2A2-0000-4000-8000-000000000002",
              "A3A3A3A3-0000-4000-8000-000000000003")


def row(uuid: str, title: str, artist: str = ARTIST, extra: str = "") -> dict:
    return {"href": f"https://distrokid.com/dashboard/album/?albumuuid={uuid}", "link_text": title,
            "text": f"{title}\n{artist}\n{extra}".strip()}


def page(rows: list[dict], text: str | None = None, *, status: int = 200, has_next: bool = False,
         url: str = "https://distrokid.com/mymusic/", count_text: str | None = None) -> dict:
    """A capture: the count is read only from `count_text`, the text the capture finds at the list itself."""
    body = text if text is not None else f"My Music\n{ARTIST}\nYou have {len(rows)} releases\nSign out"
    if count_text is None:
        count_text = "\n".join(line for line in body.splitlines() if distrokid.COUNT_WORDS.search(line))
    return {"url": url, "status": status, "text": body, "rows": rows, "has_next": has_next,
            "count_text": count_text}


def setUpModule():  # noqa: N802
    # The wording is the synthetic pages' own; on the live site it counts only once the dry scan has read it.
    distrokid.WORDING = {**distrokid.WORDING, "confirmed": True}


class ListPage(unittest.TestCase):
    def test_a_signed_in_whole_list_is_verified(self):
        got = distrokid.read_list([page([row(A1, "Night Bus"), row(A2, "Paper Moon")])], ARTIST)
        self.assertEqual((got["verified"], [r["albumuuid"] for r in got["rows"]]), (True, [A1, A2]))

    def test_a_sign_in_page_is_not_a_list(self):
        signed_out = page([], "Sign in\nEmail\nPassword\nForgot your password?")
        got = distrokid.read_list([signed_out], ARTIST)
        self.assertEqual(got["verified"], False)
        self.assertIn("signed", got["reason"])

    def test_a_redirect_to_the_sign_in_address_is_not_a_list(self):
        got = distrokid.read_list([page([], url="https://distrokid.com/signin/?next=/mymusic/")], ARTIST)
        self.assertEqual(got["verified"], False)

    def test_an_error_page_is_not_a_list(self):
        for p in (page([], "403 Forbidden", status=403), page([], "Access denied\nTest Artist", status=200),
                  page([], "Just a moment...", status=503)):
            got = distrokid.read_list([p], ARTIST)
            self.assertEqual(got["verified"], False, p)

    def test_a_page_without_the_accounts_artist_is_not_proof(self):
        got = distrokid.read_list([page([row(A1, "Night Bus", "Someone Else")],
                                        "My Music\nYou have 1 releases\nSign out")], ARTIST)
        self.assertEqual(got["verified"], False)
        self.assertIn("artist", got["reason"])

    def test_a_list_shorter_than_its_stated_count_is_not_whole(self):
        p = page([row(A1, "Night Bus")], f"My Music\n{ARTIST}\nYou have 40 releases\nSign out")
        got = distrokid.read_list([p], ARTIST)
        self.assertEqual(got["verified"], False)
        self.assertIn("40", got["reason"])

    def test_without_a_stated_count_no_list_is_whole(self):
        # "No next control" is no proof: a list that loads with "Load more", by scrolling, or that was
        # still rendering when it was captured looks the same (the owner's rule: never "absent" on doubt).
        text = f"My Music\n{ARTIST}\nSign out"
        for pages in ([page([row(A1, "Night Bus")], text, has_next=True)],
                      [page([row(A1, "Night Bus")], text, has_next=True),
                       page([row(A2, "Paper Moon")], text, has_next=False)],
                      [page([row(A1, "Night Bus")], text + "\nLoad more", has_next=False)]):
            got = distrokid.read_list(pages, ARTIST)
            self.assertEqual(got["verified"], False, pages)
            self.assertIn("count", got["reason"])
        self.assertEqual(distrokid.match("Paper Moon", ARTIST, [])["result"], "absent")  # the matcher alone

    def test_paging_ends_with_the_stated_count_read(self):
        text = f"My Music\n{ARTIST}\nYou have 2 releases\nSign out"
        got = distrokid.read_list([page([row(A1, "Night Bus")], text, has_next=True),
                                   page([row(A2, "Paper Moon")], text, has_next=False)], ARTIST)
        self.assertEqual((got["verified"], len(got["rows"])), (True, 2))

    def test_no_rows_is_whole_only_on_the_pages_own_empty_list_text(self):
        empty = distrokid.read_list([page([], f"My Music\n{ARTIST}\nSign out")], ARTIST)
        self.assertEqual(empty["verified"], False)
        said = distrokid.read_list([page([], f"My Music\n{ARTIST}\nYou haven't uploaded any music yet\nSign out")],
                                   ARTIST)
        self.assertEqual((said["verified"], said["rows"]), (True, []))

    def test_a_number_that_is_not_the_lists_count_proves_nothing(self):
        # A number elsewhere on the page ("You have 0 unread messages", "Total: 2") is not the list's count.
        for text, count_text in ((f"My Music\n{ARTIST}\nYou have 0 unread messages\nSign out", None),
                                 (f"My Music\n{ARTIST}\nTotal: 0\nSign out", None),
                                 (f"My Music\n{ARTIST}\nTotal: 0\nSign out", "Total: 0"),
                                 (f"My Music\n{ARTIST}\nYou have 0 releases\nSign out", "")):
            got = distrokid.read_list([page([], text, count_text=count_text)], ARTIST)
            self.assertEqual(got["verified"], False, (text, count_text))

    def test_a_count_needs_the_lists_noun(self):
        got = distrokid.read_list([page([row(A1, "Night Bus"), row(A2, "Paper Moon")],
                                        f"My Music\n{ARTIST}\nTotal: 2\nSign out", count_text="Total: 2")], ARTIST)
        self.assertEqual(got["verified"], False)

    def test_a_stated_zero_needs_the_pages_empty_list_words_too(self):
        got = distrokid.read_list([page([], f"My Music\n{ARTIST}\nYou have 0 releases\nSign out")], ARTIST)
        self.assertEqual(got["verified"], False)

    def test_until_the_dry_scan_confirms_the_wording_no_list_is_whole(self):
        saved = distrokid.WORDING
        distrokid.WORDING = {**saved, "confirmed": False}
        try:
            got = distrokid.read_list([page([row(A1, "Night Bus")])], ARTIST)
        finally:
            distrokid.WORDING = saved
        self.assertEqual(got["verified"], False)
        self.assertIn("dry scan", got["reason"])
        self.assertEqual(got["count_text"], "You have 1 releases")  # shown, so the dry scan can confirm it

    def test_the_capture_snippet_reads_the_count_at_the_list_itself(self):
        js = (Path(__file__).resolve().parents[1] / "references" / "distrokid-capture.js").read_text()
        self.assertIn("count_text", js)

    # The capture itself, run in node over a stand-in page (review 3, M3): a count split by inline markup is
    # one line, and a list of one release still has its count.
    def capture(self, body: list) -> dict:
        import json
        import shutil
        import subprocess
        import tempfile
        if not shutil.which("node"):
            self.skipTest("node is not installed")
        here = Path(__file__).resolve().parent
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump({"body": body}, fh)
        out = subprocess.run(["node", str(here / "fixtures" / "capture" / "run-capture.js"),
                              str(here.parent / "references" / "distrokid-capture.js"), fh.name],
                             capture_output=True, text=True, timeout=60)
        Path(fh.name).unlink()
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    @staticmethod
    def entry(uuid: str, title: str) -> dict:
        return {"tag": "div", "class": "release", "children": [
            {"tag": "a", "href": f"https://distrokid.com/dashboard/album/?albumuuid={uuid}", "children": [title]},
            {"tag": "div", "children": [ARTIST]}]}

    def test_the_capture_reads_a_count_split_by_inline_markup_as_one_line(self):
        got = self.capture([{"tag": "div", "children": [
            {"tag": "div", "children": ["You have ", {"tag": "b", "children": ["2"]}, " releases"]},
            {"tag": "div", "children": [self.entry(A1, "Night Bus"), self.entry(A2, "Paper Moon")]}]}])
        self.assertIn("You have 2 releases", got["count_text"].splitlines())
        self.assertEqual(distrokid._stated(got["count_text"]), 2)

    def test_the_capture_reads_the_count_of_a_list_of_one_release(self):
        got = self.capture([{"tag": "div", "children": [
            {"tag": "div", "children": ["You have ", {"tag": "b", "children": ["1"]}, " release"]},
            {"tag": "div", "children": [self.entry(A1, "Night Bus")]}]}])
        self.assertEqual(distrokid._stated(got["count_text"]), 1)
        self.assertNotIn("Night Bus", got["count_text"])  # the row's own text is not the count's

    def test_an_album_id_of_another_length_is_read(self):
        short = "0f3a9c21d4e8"
        got = distrokid.read_list([page([row(short, "Night Bus")])], ARTIST)
        self.assertEqual([r["albumuuid"] for r in got["rows"]], [short])

    def test_the_capture_snippet_reads_the_same_album_ids_as_the_parser(self):
        js = (Path(__file__).resolve().parents[1] / "references" / "distrokid-capture.js").read_text()
        self.assertIn("albumuuid=([A-Za-z0-9-]{8,64})", js)
        self.assertIn(distrokid.ALBUM.pattern, "albumuuid=([A-Za-z0-9-]{8,64})")
        self.assertRegex(js, r"load more")  # a "Load more" control is a next page


class Match(unittest.TestCase):
    def rows(self, *rows: dict) -> list[dict]:
        return distrokid.read_list([page(list(rows))], ARTIST)["rows"]

    def test_one_entry_of_the_song_by_the_artist_is_listed(self):
        got = distrokid.match("Night Bus", ARTIST, self.rows(row(A1, "Night Bus"), row(A2, "Night Buses")))
        self.assertEqual((got["result"], got["entry"]["albumuuid"]), ("listed", A1))

    def test_no_entry_with_the_songs_words_is_absent(self):
        got = distrokid.match("Night Bus", ARTIST, self.rows(row(A1, "Night Buses"), row(A2, "Bus Night")))
        self.assertEqual(got["result"], "absent")

    def test_another_artist_an_alias_a_credit_or_a_version_is_asked(self):
        for r, why in ((row(A1, "Night Bus", "Someone Else"), "artist"),
                       (row(A1, "Night Bus", "T. Artist"), "artist"),
                       (row(A1, "Night Bus (feat. Someone)"), "credit"),
                       (row(A1, "Night Bus ft. Someone"), "credit"),
                       (row(A1, "Night Bus (Acoustic)"), "version"),
                       (row(A1, "Night Bus - Sped Up"), "version"),
                       (row(A1, "Night Bus (2026)"), "version"),
                       (row(A1, "Night Bus Home"), "words")):
            got = distrokid.match("Night Bus", ARTIST, self.rows(r))
            self.assertEqual(got["result"], "ask", r)
            self.assertTrue(any(why in x for x in got["reasons"]), (r, got["reasons"]))

    def test_an_entry_whose_link_carries_no_title_is_found_in_its_rows_text_and_asked(self):
        # The first link of a row is often its artwork: no text, so the block's first line (a date)
        # is all the title there is. The song's words in the row's text still make it a candidate.
        r = {"href": f"https://distrokid.com/dashboard/album/?albumuuid={A1}", "link_text": "",
             "text": f"Feb 28, 2026\nNight Bus\n{ARTIST}"}
        got = distrokid.match("Night Bus", ARTIST, self.rows(r))
        self.assertEqual(got["result"], "ask")
        self.assertEqual([c["albumuuid"] for c in got["candidates"]], [A1])
        self.assertTrue(any("title" in why for why in got["reasons"]), got["reasons"])

    def test_two_entries_that_could_be_the_song_are_asked(self):
        got = distrokid.match("Night Bus", ARTIST, self.rows(row(A1, "Night Bus"), row(A2, "Night Bus")))
        self.assertEqual((got["result"], len(got["candidates"])), ("ask", 2))


def release(text: str, uuid: str = A1, status_text: str | None = None) -> dict:
    page = {"url": f"https://distrokid.com/dashboard/album/?albumuuid={uuid}", "status": 200,
            "text": f"Night Bus\n{ARTIST}\n{text}\nSign out", "rows": [], "has_next": False}
    return {**page, "status_text": status_text} if status_text is not None else page


class ReleasePage(unittest.TestCase):
    FULL = "UPC: 123456789012\nISRC: QZABC2600001\nUploaded: February 15, 2026"

    def state(self, text: str, status_text: str | None = None) -> dict:
        return distrokid.read_release(release(text, status_text=status_text), ARTIST, TODAY)

    def test_each_state_is_read_from_the_pages_own_words(self):
        cases = {
            "live": (f"Release date: February 27, 2026\n{self.FULL}\nLive in 26 stores", None),
            "scheduled": (f"Release date: 2027-01-15\n{self.FULL}", "Upcoming"),
            "in_review": (f"Release date: 2027-01-15\n{self.FULL}\nIn review", None),
            "processing": ("Release date: 2027-01-15\nUPC: pending\nISRC: pending", "Processing"),
            "needs_fix": (f"Release date: 2027-01-15\n{self.FULL}\nAction required: change the cover", None),
            "rejected": (f"Release date: 2027-01-15\n{self.FULL}\nRejected by stores", None),
            "taken_down": (f"Release date: February 27, 2026\n{self.FULL}\nTaken down", None),
        }
        for want, (text, status) in cases.items():
            got = self.state(text, status)
            self.assertEqual((got["verified"], got["state"]), (True, want), text)

    def test_help_text_elsewhere_on_the_page_does_not_set_the_state(self):
        help_text = ("\n\n\n\n\nHelp\nIf a store has rejected your release, contact us and we will look into it."
                     "\nAction required? Read our guide on what needs your attention before release day.")
        live = self.state(f"Release date: February 27, 2026\n{self.FULL}\nLive in 26 stores{help_text}")
        self.assertEqual(live["state"], "live")
        boxed = self.state(f"Release date: February 27, 2026\n{self.FULL}{help_text}", "Live")
        self.assertEqual(boxed["state"], "live")

    def test_a_status_block_without_a_state_word_or_with_several_is_unknown(self):
        # A block naming no state is not guessed from the date or the codes; one naming several (a store's
        # "Rejected" beside the release's "Live") cannot say which is the release's.
        for status in ("Status: see below", "Live\nSpotify: Rejected"):
            got = self.state(f"Release date: February 27, 2026\n{self.FULL}", status)
            self.assertEqual((got["verified"], got["state"]), (True, "unknown"), status)

    def test_without_a_status_the_page_shows_the_state_is_unknown_never_guessed(self):
        got = self.state(f"Release date: 2027-01-15\n{self.FULL}")
        self.assertEqual((got["verified"], got["state"]), (True, "unknown"))

    def test_the_facts_are_kept(self):
        got = self.state(f"Release date: February 27, 2026\n{self.FULL}\nLive in 26 stores")
        self.assertEqual({k: got[k] for k in ("release_date", "upload_date", "upc", "isrc", "stores", "albumuuid")},
                         {"release_date": "2026-02-27", "upload_date": "2026-02-15", "upc": "123456789012",
                          "isrc": "QZABC2600001", "stores": 26, "albumuuid": A1})

    def test_processing_without_upc_or_isrc_records_neither(self):
        got = self.state("Release date: 2027-01-15", "Processing")
        self.assertEqual((got["state"], got.get("upc"), got.get("isrc")), ("processing", None, None))

    def test_a_release_page_without_a_date_or_signed_out_is_not_verified(self):
        self.assertEqual(self.state(self.FULL)["verified"], False)
        out = distrokid.read_release({**release(self.FULL), "text": "Sign in\nPassword"}, ARTIST, TODAY)
        self.assertEqual(out["verified"], False)


if __name__ == "__main__":
    unittest.main()
