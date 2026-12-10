"""Reading the distributor's two pages: My Music, and one release's page.

Why these tests. A failed read looked like "not found": a signed-out page, an error page or a list cut
short has no song on it either, and the earlier reading took that as "never submitted". So "not listed"
needs proof that the account was signed in and the list was whole, and every other page is "not
verified" with its reason. An entry that differs from the song by artist, credit or version, or two
entries that could be it, are asked, never taken.

The page texts are synthetic, in the shape the dry scan of 2026-12-09 read on the live My Music page: a
release is one link whose text is its title, "Single" and the artist on three lines; the artist is shown
as the account spells it (the name without its space); the list states no count, and is whole once
its "Show all releases" button reads "Show fewer releases" with nothing more to load.
"""

from __future__ import annotations

import json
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
    """A row in My Music's shape (title, format and artist on the link's lines), with `extra` beside it."""
    return {"href": f"https://distrokid.com/dashboard/album/?albumuuid={uuid}",
            "link_text": f"{title}\nSingle\n{artist}", "text": f"{title}\nSingle\n{artist}\n{extra}".strip()}


def live_row(uuid: str, title: str, artist: str = ARTIST) -> dict:
    """A row as My Music renders it: the link's text is the title, the format and the artist."""
    return {"href": f"https://distrokid.com/dashboard/album/?albumuuid={uuid}",
            "link_text": f"{title}\nSingle\n{artist}", "text": f"{title}\nSingle\n{artist}"}



def read_list(pages: list[dict], artist: str) -> dict:
    return distrokid.read_list(pages, artist)

EXPANDED = "Show fewer releases"
COLLAPSED = "Show all releases"


def page(rows: list[dict], text: str | None = None, *, status: int = 200, has_next: bool = False,
         url: str = "https://distrokid.com/mymusic/", toggle_text: str | None = EXPANDED) -> dict:
    """A capture: the list's own button (`toggle_text`) says whether every release is shown."""
    body = text if text is not None else f"My Music\n{ARTIST}\nSign out"
    return {"url": url, "status": status, "text": body, "rows": rows, "has_next": has_next,
            "toggle_text": toggle_text}


class ListPage(unittest.TestCase):
    def test_a_signed_in_whole_list_is_verified(self):
        got = read_list([page([row(A1, "Night Bus"), row(A2, "Paper Moon")])], ARTIST)
        self.assertEqual((got["verified"], [r["albumuuid"] for r in got["rows"]]), (True, [A1, A2]))

    def test_a_sign_in_page_is_not_a_list(self):
        signed_out = page([], "Sign in\nEmail\nPassword\nForgot your password?")
        got = read_list([signed_out], ARTIST)
        self.assertEqual(got["verified"], False)
        self.assertIn("signed", got["reason"])

    def test_a_redirect_to_the_sign_in_address_is_not_a_list(self):
        got = read_list([page([], url="https://distrokid.com/signin/?next=/mymusic/")], ARTIST)
        self.assertEqual(got["verified"], False)

    def test_an_error_page_is_not_a_list(self):
        for p in (page([], "403 Forbidden", status=403), page([], "Access denied\nTest Artist", status=200),
                  page([], "Just a moment...", status=503)):
            got = read_list([p], ARTIST)
            self.assertEqual(got["verified"], False, p)

    def test_a_page_without_the_accounts_artist_is_not_proof(self):
        got = read_list([page([row(A1, "Night Bus", "Someone Else")],
                                        "My Music\nYou have 1 releases\nSign out")], ARTIST)
        self.assertEqual(got["verified"], False)
        self.assertIn("artist", got["reason"])

    def test_the_artists_words_elsewhere_on_the_page_are_no_proof_of_the_account(self):
        # As for a row (review 5, R5D-3): the account's artist is a line of its own, never words of a title or
        # of a longer name, which another account's page can hold.
        for line in ("Neon Hearts Tribute", "DJ Neon Hearts", "Welcome back, Neon Hearts fan"):
            got = read_list([page([live_row(A1, "Night Bus", "Someone")], f"My Music\n{line}\nSign out")],
                            "Neon Hearts")
            self.assertEqual((got["verified"], got["readable"]), (False, False), line)
            self.assertIn("artist", got["reason"], line)
        rel = distrokid.read_release({**release("Release date: February 27, 2026"),
                                      "text": "Neon Hearts Tribute\nRelease date: February 27, 2026\nSign out"},
                                     "Neon Hearts", TODAY)
        self.assertEqual(rel["verified"], False)

    def test_a_list_is_whole_once_its_button_reads_show_fewer_releases(self):
        got = read_list([page([row(A1, "Night Bus")], toggle_text=EXPANDED)], ARTIST)
        self.assertEqual((got["verified"], got["stated"]), (True, 1))

    def test_a_collapsed_list_is_not_whole(self):
        # My Music shows five releases until "Show all releases" is pressed; every release is in the page
        # even then, but only the button's own words say they are all shown.
        got = read_list([page([row(A1, "Night Bus")], toggle_text=COLLAPSED)], ARTIST)
        self.assertEqual(got["verified"], False)
        self.assertIn(COLLAPSED, got["reason"])

    def test_without_the_lists_button_no_list_is_whole(self):
        # "No next control" is no proof: a list that loads with "Load more", by scrolling, or that was
        # still rendering when it was captured looks the same (the owner's rule: never "absent" on doubt).
        for pages in ([page([row(A1, "Night Bus")], toggle_text=None)],
                      [page([row(A1, "Night Bus")], toggle_text="")],
                      [page([row(A1, "Night Bus")], toggle_text="Show fewer")]):
            got = read_list(pages, ARTIST)
            self.assertEqual(got["verified"], False, pages)
            self.assertIn(EXPANDED, got["reason"])
        self.assertEqual(distrokid.match("Paper Moon", ARTIST, [])["result"], "absent")  # the matcher alone

    def test_a_control_that_loads_more_keeps_the_list_open(self):
        for pages in ([page([row(A1, "Night Bus")], has_next=True)],
                      [page([row(A1, "Night Bus")]), page([row(A2, "Paper Moon")], toggle_text=None)]):
            got = read_list(pages, ARTIST)
            self.assertEqual(got["verified"], False, pages)

    def test_the_last_page_carries_the_proof(self):
        got = read_list([page([row(A1, "Night Bus")], has_next=True, toggle_text=None),
                                   page([row(A2, "Paper Moon")])], ARTIST)
        self.assertEqual((got["verified"], len(got["rows"])), (True, 2))

    def test_the_buttons_words_are_read_whatever_their_case_and_spacing(self):
        got = read_list([page([row(A1, "Night Bus")], toggle_text="  show  FEWER releases ")], ARTIST)
        self.assertEqual(got["verified"], True)

    def test_no_rows_is_never_whole_while_the_empty_list_words_are_unconfirmed(self):
        # The live page with no release has not been read, so its words are not known (WORDING["empty"]).
        for text in (f"My Music\n{ARTIST}\nSign out",
                     f"My Music\n{ARTIST}\nYou haven't uploaded any music yet\nSign out"):
            got = read_list([page([], text)], ARTIST)
            self.assertEqual(got["verified"], False, text)

    def test_the_wording_is_confirmed_by_the_dry_scan(self):
        self.assertEqual(distrokid.WORDING["confirmed"], True)
        self.assertEqual(distrokid.WORDING["expanded"], EXPANDED)
        self.assertIn("2026-12-09", distrokid.WORDING["evidence"])

    def test_until_the_wording_is_confirmed_no_list_is_whole(self):
        saved = distrokid.WORDING
        distrokid.WORDING = {**saved, "confirmed": False}
        try:
            got = read_list([page([row(A1, "Night Bus")])], ARTIST)
        finally:
            distrokid.WORDING = saved
        self.assertEqual(got["verified"], False)
        self.assertIn("dry scan", got["reason"])
        self.assertEqual(got["toggle_text"], EXPANDED)  # shown, so a dry scan can check it

    def test_the_capture_snippet_reads_the_lists_button(self):
        js = (Path(__file__).resolve().parents[1] / "references" / "distrokid-capture.js").read_text()
        self.assertIn("toggle_text", js)
        self.assertIn("show-all-btn", js)
        self.assertNotIn("count_text", js)

    # The capture itself, run in node over a stand-in page in My Music's own shape.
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
    def entry(uuid: str, title: str, artist: str = ARTIST) -> dict:
        href = f"https://distrokid.com/dashboard/album/?albumuuid={uuid}"
        return {"tag": "div", "class": "release", "children": [
            {"tag": "a", "href": href, "children": [{"tag": "img"}]},
            {"tag": "a", "href": href, "children": [{"tag": "div", "children": [title]},
                                                    {"tag": "div", "children": ["Single"]},
                                                    {"tag": "div", "children": [artist]}]}]}

    def test_the_capture_reads_the_lists_button_and_each_rows_title(self):
        got = self.capture([{"tag": "div", "children": [
            {"tag": "div", "children": [self.entry(A1, "Night Bus"), self.entry(A2, "Paper Moon")]},
            {"tag": "button", "id": "show-all-btn", "children": [EXPANDED]}]}])
        self.assertEqual((got["toggle_text"], got["has_next"]), (EXPANDED, False))
        listing = read_list([got | {"text": f"My Music\n{ARTIST}\n{EXPANDED}\nSign out"}], ARTIST)
        self.assertEqual((listing["verified"], [r["title"] for r in listing["rows"]]),
                         (True, ["Night Bus", "Paper Moon"]))

    def test_the_capture_reads_a_collapsed_list_as_collapsed(self):
        got = self.capture([{"tag": "div", "children": [
            {"tag": "div", "children": [self.entry(A1, "Night Bus")]},
            {"tag": "button", "id": "show-all-btn", "children": [COLLAPSED]}]}])
        self.assertEqual(got["toggle_text"], COLLAPSED)


    def test_an_album_id_of_another_length_is_read(self):
        short = "0f3a9c21d4e8"
        got = read_list([page([row(short, "Night Bus")])], ARTIST)
        self.assertEqual([r["albumuuid"] for r in got["rows"]], [short])

    def test_the_capture_snippet_reads_the_same_album_ids_as_the_parser(self):
        js = (Path(__file__).resolve().parents[1] / "references" / "distrokid-capture.js").read_text()
        self.assertIn("albumuuid=([A-Za-z0-9-]{8,64})", js)
        self.assertIn(distrokid.ALBUM.pattern, "albumuuid=([A-Za-z0-9-]{8,64})")
        self.assertRegex(js, r"load more")  # a "Load more" control is a next page


class LiveShape(unittest.TestCase):
    """What the dry scan found on the live page: these failed every match before."""

    def test_a_rows_title_is_its_links_first_line(self):
        got = read_list([page([live_row(A1, "Night Bus"), live_row(A2, "Paper Moon")])], ARTIST)
        self.assertEqual([r["title"] for r in got["rows"]], ["Night Bus", "Paper Moon"])
        found = distrokid.match("Night Bus", ARTIST, got["rows"])
        self.assertEqual((found["result"], found["entry"]["albumuuid"]), ("listed", A1))

    def test_the_artist_is_compared_ignoring_spaces_and_case(self):
        shown = "TESTARTIST"
        got = read_list([page([live_row(A1, "Night Bus", shown)], f"My Music\n{shown}\nSign out")],
                                  ARTIST)
        self.assertEqual(got["verified"], True, got["reason"])
        self.assertEqual(distrokid.match("Night Bus", ARTIST, got["rows"])["result"], "listed")
        rel = distrokid.read_release({**release("Release date: February 27, 2026\nLive in 26 stores"),
                                      "text": f"Night Bus\n{shown}\nRelease date: February 27, 2026\nSign out"},
                                     ARTIST, TODAY)
        self.assertEqual(rel["verified"], True, rel.get("reason"))

    def test_another_name_is_still_another_artist(self):
        for shown in ("Test Artists", "Test-Artist2", "T. Artist"):
            got = read_list([page([live_row(A1, "Night Bus", shown)], f"My Music\n{shown}\nSign out")],
                                      ARTIST)
            self.assertEqual(got["verified"], False, shown)
            mixed = read_list([page([live_row(A1, "Night Bus", shown)])], ARTIST)
            self.assertEqual(distrokid.match("Night Bus", ARTIST, mixed["rows"])["result"], "ask", shown)

class Match(unittest.TestCase):
    def rows(self, *rows: dict) -> list[dict]:
        return read_list([page(list(rows))], ARTIST)["rows"]

    # Review 5 (R5D-3): one DistroKid account holds several artists, so the artist is read from the row's
    # own artist line, never from words anywhere in the row: the title, or a longer name, can hold them.
    def neon(self, title: str, shown: str) -> list[dict]:
        return read_list([page([live_row(A1, title, shown)], "My Music\nNeon Hearts\nSign out")],
                                   "Neon Hearts")["rows"]

    def test_the_artists_name_in_the_title_is_not_the_artist(self):
        got = distrokid.match("Neon Hearts Tribute", "Neon Hearts", self.neon("Neon Hearts Tribute", "Someone"))
        self.assertEqual(got["result"], "ask")
        self.assertTrue(any(r.startswith("artist") for r in got["reasons"]), got["reasons"])

    def test_a_longer_name_built_on_the_artists_is_another_artist(self):
        for shown in ("Neon Hearts Collective", "DJ Neon Hearts"):
            got = distrokid.match("Night Bus", "Neon Hearts", self.neon("Night Bus", shown))
            self.assertEqual(got["result"], "ask", shown)

    def test_an_accounts_own_name_with_an_ampersand_is_still_its_artist(self):
        rows = read_list([page([live_row(A1, "Night Bus", "Salt & Ash")], "My Music\nSalt & Ash\nSign out")],
                                   "Salt & Ash")["rows"]
        self.assertEqual(distrokid.match("Night Bus", "Salt & Ash", rows)["result"], "listed")

    def test_a_shared_artist_line_is_a_credit_and_asked(self):
        for shown in ("Neon Hearts & Ava", "Neon Hearts x Ava", "Neon Hearts with Ava"):
            got = distrokid.match("Night Bus", "Neon Hearts", self.neon("Night Bus", shown))
            self.assertEqual(got["result"], "ask", shown)
            self.assertTrue(any(r.startswith("credit") for r in got["reasons"]), (shown, got["reasons"]))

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


# A release page in the live page's structure, with invented values. The structure is DistroKid's own, read
# from the live DOM of every release page of the account on 2026-12-10 (all alike): the release's status is a
# card, `div.message-section.card`, holding the status sentence in a child whose class names the state
# (`div.allGoodInStores`) and `div#editReleaseDiv` with the `a#js-review-album-button` link "Edit Release";
# a plain `div` wraps the card, and `div.mobileFullBleed` with the track list follows. Earlier fixtures were
# built from the third pass's accessibility snapshot, which leaves such unnamed wrappers out, so the capture
# read the link's own parent (the fourth pass: "Edit Release" alone) and every state stayed unknown.
ICON = "\ue900"
FACTS = ["Night Bus", "TestArtist", "Record Label: Test Records", "Upload date: January 2, 2026",
         "Preorder date: January 3, 2026", "Release date: January 9, 2026", "DistroKid UPC: 123456789012"]
DELIVERED = "This single was successfully processed and delivered to stores."
EDIT = "Edit Release"
LIVE_CLASS = "allGoodInStores"
REST = ["Track list", "1", "Night Bus", "ISRC", "QZAAA2600001", "Not all stores provide us with links.",
        "Delivered to 150 streaming platforms and stores", "Add To More Stores",
        "A release that was rejected by a store is shown here."]


def div(*children, **attrs) -> dict:
    return {"tag": "div", "children": list(children), **attrs}


def edit_link() -> dict:
    return {"tag": "a", "id": "js-review-album-button", "class": "buttonSmall dashboard-button",
            "href": "https://distrokid.com/dashboard/album/edit/?albumuuid=x", "children": [EDIT]}


def live_dom(*, title: str = "Night Bus", status: str = DELIVERED, status_class: str = LIVE_CLASS,
             card: str = "card", links: int = 1, card_holds: str = "") -> list:
    """The page as nested elements, after the live DOM. `card`: "card" (`div.message-section.card`, as live)
    or "plain" (the same elements without the card's class). `links`: how many `#js-review-album-button`
    the page has (the second in the track list). `card_holds`: "title" or "tracks" put into the card too."""
    facts = div(div(title), div(FACTS[1]), div(*[div(x) for x in FACTS[2:]]))
    rest = div(*[div(x) for x in REST], *[div(edit_link()) for _ in range(max(0, links - 1))],
               **{"class": "mobileFullBleed"})
    inside = [div(status, **{"class": status_class}), *([div(edit_link(), id="editReleaseDiv")] if links else [])]
    if card_holds == "title":
        inside.insert(0, div(title))
    if card_holds == "tracks":
        inside.append(div(*[div(x) for x in REST * 3]))
    status_card = div(*inside, **({"class": "message-section card"} if card == "card" else {}))
    nav = div({"tag": "a", "href": "https://distrokid.com/mymusic/", "children": ["My Music"]})
    return [nav, div(div(facts, div(status_card), rest), id="content")]


def live_release(*, title: str = "Night Bus", status: str = DELIVERED, block: str | None = None,
                 status_class: str | None = LIVE_CLASS) -> dict:
    lines = ["Upload", "My Music", title] + FACTS[1:] + [status, EDIT] + REST + ["Sign out"]
    page = {"url": f"https://distrokid.com/dashboard/album/?albumuuid={A1}", "status": 200,
            "text": "\n".join(lines), "rows": [], "has_next": False, "status_text": ""}
    page["status_block"] = f"{status}\n{EDIT}" if block is None else block
    return page | ({"status_class": status_class} if status_class is not None else {})


class LiveReleasePage(unittest.TestCase):
    def read(self, **kw) -> dict:
        return distrokid.read_release(live_release(**kw), "TestArtist", TODAY)

    def test_the_status_beside_edit_release_upc_and_store_count_are_read(self):
        got = self.read()
        self.assertEqual((got["verified"], got["state"], got["upc"], got["stores"], got["isrc"],
                          got["release_date"], got["upload_date"]),
                         (True, "live", "123456789012", 150, "QZAAA2600001", "2026-01-09", "2026-01-02"))

    # The card's class is the structured signal beside the sentence: `live` needs both, and the classes of
    # other states are not known, so they are never guessed (from the sentence or the class).
    def test_live_needs_the_cards_class_and_its_sentence_to_agree(self):
        cases = {("allGoodInStores", "This single needs your attention: action required."): "unknown",
                 ("needsAttention", DELIVERED): "unknown",
                 ("needsAttention", "This single needs your attention: action required."): "unknown",
                 ("allGoodInStores otherState", DELIVERED): "unknown",
                 ("", DELIVERED): "unknown",
                 (None, DELIVERED): "unknown",
                 ("allGoodInStores", DELIVERED): "live"}
        for (cls, status), want in cases.items():
            with self.subTest(cls=cls, status=status):
                self.assertEqual(self.read(status=status, status_class=cls)["state"], want)

    def test_a_status_block_of_more_than_the_sentence_leaves_the_state_unknown(self):
        for block in (f"Night Bus\nTestArtist\n{DELIVERED}\n{EDIT}",
                      f"Action required: update your payout details\n{DELIVERED}\n{EDIT}",
                      f"Rejected\n{EDIT}", ""):
            with self.subTest(block=block):
                self.assertEqual(self.read(block=block)["state"], "unknown")

    # Verification 2, V2-1: "live" only from the delivered sentence itself, never from a "delivered" in a
    # sentence that negates it or puts it ahead.
    def test_a_negated_or_future_delivery_is_no_live(self):
        for status in ("This single has not been delivered to stores yet.",
                       "This single will be delivered to stores on January 9.",
                       "This single was not successfully processed and delivered to stores.",
                       "This single is live."):
            with self.subTest(status=status):
                self.assertEqual(self.read(status=status)["state"], "unknown")

    # Verification 2, V2-3: only DistroKid's own wording of the sentence is read.
    def test_another_wording_of_the_sentence_is_not_read(self):
        self.assertEqual(self.read(status="Your single was successfully processed and delivered to stores.")["state"],
                         "unknown")

    def test_a_state_word_in_the_title_leaves_the_state_unknown(self):
        for title in ("Rejected", "Taken Down", "Under Review", "Upcoming"):
            with self.subTest(title=title):
                got = self.read(title=title)
                self.assertEqual((got["state"], got["upc"], got["stores"]), ("unknown", "123456789012", 150))

    def test_several_states_near_the_date_leave_the_state_unknown(self):
        got = distrokid.read_release(release("Release date: February 27, 2026\nRejected\nLive"), ARTIST, TODAY)
        self.assertEqual(got["state"], "unknown")

    def test_a_capture_without_the_status_block_reads_no_state_from_the_page(self):
        page = live_release()
        del page["status_block"]
        self.assertEqual(distrokid.read_release(page, "TestArtist", TODAY)["state"], "unknown")

    # Verification 2, V2-2: without the field nothing is guessed, not even from a short line by the date.
    def test_a_capture_without_the_status_block_reads_no_state_next_to_the_date(self):
        for label in ("Live Nation Records", "Scheduled Records"):
            with self.subTest(label=label):
                got = distrokid.read_release(release(f"Record Label: {label}\nRelease date: February 27, 2026"),
                                             ARTIST, TODAY)
                self.assertEqual(got["state"], "unknown")

    def test_labels_match_whole_words_only(self):
        page = live_release(title="Upcoming Isrcs")
        page["text"] = "Upcoming\n" + page["text"]
        got = distrokid.read_release(page, "TestArtist", TODAY)
        self.assertEqual((got["upc"], got["isrc"]), ("123456789012", "QZAAA2600001"))

    # The capture, run over the live DOM's structure.
    def capture_read(self, **kw) -> tuple[dict, dict]:
        got = ListPage.capture(self, live_dom(**kw))
        page = live_release(title=kw.get("title", "Night Bus")) | {
            "status_block": got["status_block"], "status_class": got["status_class"]}
        return got, distrokid.read_release(page, "TestArtist", TODAY)

    def test_the_capture_takes_the_status_card_and_its_class(self):
        got, read = self.capture_read()
        self.assertEqual(got["status_block"].splitlines(), [DELIVERED, EDIT])
        self.assertEqual((got["status_class"], read["state"]), (LIVE_CLASS, "live"))

    def test_an_unknown_class_on_the_card_gives_no_state(self):
        got, read = self.capture_read(status_class="newStatusWeDoNotKnow")
        self.assertEqual((got["status_class"], read["state"]), ("newStatusWeDoNotKnow", "unknown"))

    def test_a_card_that_also_holds_the_title_gives_no_state(self):
        self.assertEqual(self.capture_read(title="Rejected", card_holds="title")[1]["state"], "unknown")

    def test_a_card_over_300_characters_gives_no_block(self):
        got, read = self.capture_read(card_holds="tracks")
        self.assertEqual((got["status_block"], read["state"]), ("", "unknown"))

    def test_no_control_or_two_give_no_block(self):
        for links in (0, 2):
            with self.subTest(links=links):
                got, read = self.capture_read(links=links)
                self.assertEqual((got["status_block"], got["status_class"], read["state"]), ("", "", "unknown"))

    # Without the card's class the text walk-up is the fallback: the first ancestor of the control holding
    # more than it. It finds the sentence, but with no class `live` is not read.
    def test_without_the_card_the_walk_up_finds_the_sentence_but_states_nothing(self):
        got, read = self.capture_read(card="plain")
        self.assertEqual((got["status_block"].splitlines(), got["status_class"], read["state"]),
                         ([DELIVERED, EDIT], "", "unknown"))

    def test_the_controls_ancestors_are_described_without_their_text(self):
        got = ListPage.capture(self, live_dom())
        path = got["status_path"]
        self.assertEqual([set(x) for x in path], [{"tag", "id", "class", "text_length"}] * 5)
        self.assertEqual([(x["tag"], x["id"], x["class"]) for x in path[:2]],
                         [("div", "editReleaseDiv", ""), ("div", "", "message-section card")])
        self.assertEqual(path[1]["text_length"], len(f"{DELIVERED}\n{EDIT}"))
        self.assertNotIn("Night Bus", json.dumps(path))
        self.assertEqual(ListPage.capture(self, live_dom(links=0))["status_path"], [])


class ReleasePage(unittest.TestCase):
    FULL = "UPC: 123456789012\nISRC: QZABC2600001\nUploaded: February 15, 2026"

    def state(self, text: str, status_text: str | None = None) -> dict:
        return distrokid.read_release(release(text, status_text=status_text), ARTIST, TODAY)

    # Each state as the page's status elements name it; a capture without them or the status block
    # gives none (verification 2, V2-2).
    def test_each_state_is_read_from_the_pages_own_words(self):
        cases = {
            "live": (f"Release date: February 27, 2026\n{self.FULL}", "Live in 26 stores"),
            "scheduled": (f"Release date: 2027-01-15\n{self.FULL}", "Upcoming"),
            "in_review": (f"Release date: 2027-01-15\n{self.FULL}", "In review"),
            "processing": ("Release date: 2027-01-15\nUPC: pending\nISRC: pending", "Processing"),
            "needs_fix": (f"Release date: 2027-01-15\n{self.FULL}", "Action required: change the cover"),
            "rejected": (f"Release date: 2027-01-15\n{self.FULL}", "Rejected by stores"),
            "taken_down": (f"Release date: February 27, 2026\n{self.FULL}", "Taken down"),
        }
        for want, (text, status) in cases.items():
            got = self.state(text, status)
            self.assertEqual((got["verified"], got["state"]), (True, want), text)

    def test_help_text_elsewhere_on_the_page_does_not_set_the_state(self):
        help_text = ("\n\n\n\n\nHelp\nIf a store has rejected your release, contact us and we will look into it."
                     "\nAction required? Read our guide on what needs your attention before release day.")
        live = self.state(f"Release date: February 27, 2026\n{self.FULL}{help_text}", "Live in 26 stores")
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
