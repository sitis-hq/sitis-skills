"""The distributor's two pages, read from captured text: My Music, and one release's page.

Only these two pages are read, by navigation; nothing on them is pressed but My Music's "Show all
releases" button, once, and its paging, and nothing is changed. A page arrives as
the capture of `references/distrokid-capture.js` (`{url, status, text, rows, has_next, toggle_text}`):
the page's visible text, for every link that carries an `albumuuid` the text of the largest block
around it that holds no other release, so a row is found whatever the layout, and the words of the
list's own "Show all releases" button.

What the reader proves before "not listed" (CONTRACT.md, "What is already out"): the page is the
signed-in account's (its artist name is on it, and it is neither a sign-in page nor an error page),
and the list is whole. My Music states no count of releases anywhere (the dry scan of 2026-12-09, and
the owner by eye): it shows five releases and a "Show all releases" button, which reads "Show fewer
releases" once every release is shown. So the list is whole when, on its last page, that button reads
"Show fewer releases" and no control loads more (the owner's rule, replacing an earlier stated-count
rule the live page could never meet). No button is no proof, whatever the paging shows (a "Load more"
list, an infinite scroll and a list still rendering look like a last page), and an empty list is not
proven while the page's words for it are unknown. Anything else is "not verified" with its reason,
which is never read as "not listed".

A state is read only from the page's status (the capture's `status_text`), else from the "Edit Release"
control's status card (`status_block`, with its class `status_class`), which on the live page holds one
sentence, "This single was successfully processed and delivered to stores.", in `div.allGoodInStores`:
`live` only when that class and that sentence agree, no other state from the card, and nothing
else: never from words anywhere on the page (help text and banners say "rejected" too); a
listing whose state is not shown is `unknown`, still listed and so still out.

The words a state is read from are DistroKid's as far as they are known without its help pages (they
refuse automated reading); the dry scan confirms them on the live pages before any write is enabled.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

STATES = ("live", "scheduled", "in_review", "processing", "needs_fix", "rejected", "taken_down", "unknown")
# A state the distributor allows no pitch in: a live song is no longer eligible, the others are not
# releasable until the owner acts on the distributor's site.
NO_PITCH = ("live", "needs_fix", "rejected", "taken_down")
ALBUM = re.compile(r"albumuuid=([A-Za-z0-9-]{8,64})")
SIGNED_OUT = re.compile(r"\b(?:sign in|log in|forgot (?:your )?password|create (?:an )?account)\b", re.I)
SIGNED_IN = re.compile(r"\b(?:sign out|log out)\b", re.I)
ERROR = re.compile(r"\b(?:403|forbidden|access denied|just a moment|too many requests|page not found|"
                   r"something went wrong|internal server error)\b", re.I)
SIGN_IN_URL = re.compile(r"/(?:signin|login|sign-in|log-in)\b", re.I)
# The list's button, as the dry scan read it on the live My Music page: `button#show-all-btn`, one element
# whose words change when it is pressed. Only "expanded" proves a list whole. The words for an empty list
# were not seen (both projects have releases), so a list of no rows is never whole while "empty" is None.
WORDING = {"confirmed": True, "control": "button#show-all-btn", "collapsed": "Show all releases",
           "expanded": "Show fewer releases", "empty": None,
           "evidence": "dry scan of 2026-12-09 (both projects, one account): every release read after the button, "
                       "as many as the owner counted on My Music, which states no count"}
# Order matters: a page that says it was taken down also shows its old release date.
STATE_WORDS = (
    ("taken_down", re.compile(r"\b(?:taken down|removed from (?:all )?stores|takedown complete)\b", re.I)),
    ("rejected", re.compile(r"\b(?:rejected|denied by|was not approved)\b", re.I)),
    ("needs_fix", re.compile(r"\b(?:action required|needs? (?:your )?attention|please fix|needs? fix)\b", re.I)),
    ("in_review", re.compile(r"\b(?:in review|pending review|awaiting review|under review)\b", re.I)),
    ("processing", re.compile(r"\bprocessing\b", re.I)),
    ("scheduled", re.compile(r"\b(?:upcoming|scheduled)\b", re.I)),
    ("live", re.compile(r"\b(?:live|in stores|delivered)\b", re.I)),
)
CREDIT = re.compile(r"\b(?:feat|ft|featuring)\b\.?", re.I)
# An artist line naming more than one artist: a credit, never the account's artist alone.
SHARED = re.compile(r"(?:^|\s)(?:&|x|with|and|feat\.?|ft\.?|featuring)(?:\s|$)|,", re.I)
VERSION_WORDS = {"remix", "acoustic", "sped", "slowed", "live", "instrumental", "version", "edit", "remaster",
                 "remastered", "extended", "radio", "demo", "mix", "reverb", "nightcore", "karaoke", "cover"}
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), start=1)}


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", (text or "").casefold())


def artist_shown(text: str, artist: str) -> bool:
    """The account's artist is a line of this page: a line equal to the name, spaces and case ignored.

    The page-level proof of the signed-in account. DistroKid shows the account's artist on a line of its
    own, a row's artist line or the account's name, spelled as the account spells it ("NeonHearts" for
    "Neon Hearts"). The name's words inside a longer line are no proof: a title ("Neon Hearts Tribute")
    or a longer name ("DJ Neon Hearts") on another account's page holds them too (review 5, as for a row).
    """
    want = _compact(artist)
    return bool(want) and any(_compact(line) == want for line in (text or "").splitlines())


def _words(text: str) -> str:
    return " ".join((text or "").split()).casefold()


def tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", (text or "").casefold())


def _has_run(haystack: list[str], needle: list[str]) -> bool:
    n = len(needle)
    return n > 0 and any(haystack[i:i + n] == needle for i in range(len(haystack) - n + 1))


def parse_date(text: str) -> str | None:
    """An ISO day from the forms the page may use: 2026-02-27, February 27, 2026, Feb 27 2026, 02/27/2026."""
    text = text.strip()
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        y, mo, d = map(int, m.groups())
    elif m := re.search(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", text):
        mo = MONTHS.get(m.group(1).lower())
        if mo is None:
            return None
        d, y = int(m.group(2)), int(m.group(3))
    elif m := re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", text):
        mo, d, y = map(int, m.groups())
    else:
        return None
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def _labelled(text: str, label: str) -> str | None:
    # A whole word: "Upcoming" on a title line is not the "UPC" label (review 6, R6-5).
    m = re.search(rf"(?im)^\s*{label}\b\s*:?\s*(.+)$", text)
    return m.group(1).strip() if m else None


def signed_in(page: dict[str, Any], artist: str) -> str | None:
    """Why this page is not the signed-in account's own, or None when it is."""
    text = str(page.get("text") or "")
    status = page.get("status")
    if isinstance(status, int) and status >= 400:
        return f"the page answered HTTP {status}"
    if SIGN_IN_URL.search(str(page.get("url") or "")):
        return "the page is the sign-in page (signed out)"
    if ERROR.search(text):
        return f"the page is an error page ({ERROR.search(text).group(0)})"
    if SIGNED_OUT.search(text) and not SIGNED_IN.search(text):
        return "the page asks to sign in (signed out)"
    if not artist_shown(text, artist):
        return f"the account's artist {artist!r} is not on the page, so it is not proof of the signed-in account"
    return None


def signed_out(page: dict[str, Any]) -> bool:
    """The page is the sign-in page, or asks to sign in: the one failure a new session fixes.

    An error page, a challenge page or a page without the artist is not read either, but a sign-in
    request would not fix it, and would spend the account's one request of the half day.
    """
    text = str(page.get("text") or "")
    return bool(SIGN_IN_URL.search(str(page.get("url") or "")) or (SIGNED_OUT.search(text) and not SIGNED_IN.search(text)))


def row_of(raw: dict[str, Any]) -> dict[str, Any] | None:
    m = ALBUM.search(str(raw.get("href") or ""))
    if not m:
        return None
    text = str(raw.get("text") or "")
    # The title link's text is the title, the format and the artist on lines of their own ("Night Bus /
    # Single / Test Artist"): the title is its first line.
    link = [line.strip() for line in str(raw.get("link_text") or "").splitlines() if line.strip()]
    title = (link[0] if link else "") or _first_line(text)
    # The artist is the link's last line, read only from a link that holds more than its title: a row
    # whose artist line is not read has no artist, never one guessed from words elsewhere in the row.
    return {"albumuuid": m.group(1), "title": title, "text": text, "artist": link[-1] if len(link) > 1 else None}


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def read_list(pages: list[dict[str, Any]], artist: str) -> dict[str, Any]:
    """My Music, page by page → {verified, reason, rows, stated, toggle_text, readable}.

    `readable`: every page is the signed-in account's, so its rows are the account's releases even when
    the list is not proven whole (a lone entry of the song is then still its listing; only "absent" needs
    the whole list).
    """
    if not pages:
        return {"verified": False, "reason": "no page was read", "rows": [], "stated": None, "toggle_text": "",
                "readable": False}
    rows: list[dict[str, Any]] = []
    for n, p in enumerate(pages, start=1):
        why = signed_in(p, artist)
        if why:
            return {"verified": False, "reason": f"page {n}: {why}", "rows": [], "stated": None, "toggle_text": "",
                    "readable": False}
        for raw in p.get("rows") or []:
            r = row_of(raw)
            if r and all(x["albumuuid"] != r["albumuuid"] for x in rows):
                rows.append(r)

    last = pages[-1]
    toggle = str(last.get("toggle_text") or "").strip()

    def out(verified: bool, reason: str | None) -> dict[str, Any]:
        # `stated` is the whole list's size, once it is proven whole; the page itself states none.
        return {"verified": verified, "reason": reason, "rows": rows, "stated": len(rows) if verified else None,
                "toggle_text": toggle, "readable": True}

    if not rows:
        empty = WORDING.get("empty")
        if not (empty and any(_words(empty) in _words(str(p.get("text") or "")) for p in pages)):
            return out(False, "no release was read, and DistroKid's words for an empty list are not known: an "
                       "empty read is not proof that there is nothing")
    elif last.get("has_next"):
        return out(False, f"{len(rows)} rows were read and the last page still has a control that loads more")
    elif _words(toggle) != _words(WORDING["expanded"]):
        shown = f"it reads {toggle!r}" if toggle else "there is none"
        return out(False, f"{len(rows)} rows were read, and the list is proven whole only when its button reads "
                   f"{WORDING['expanded']!r} ({shown}): press {WORDING['collapsed']!r}, then capture")
    if not WORDING.get("confirmed"):
        return out(False, "DistroKid's list wording is not confirmed on the live page: a dry scan confirms it "
                   "(lib/release_media/distrokid.py, WORDING) before a read proves a list whole")
    return out(True, None)


def _version_suffix(title_tokens: list[str], raw_title: str) -> bool:
    if re.search(r"[(\[]\s*(?:19|20)\d{2}\s*[)\]]", raw_title):
        return True
    return bool(set(title_tokens) & VERSION_WORDS)


def match(title: str, artist: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Which entry is the song: listed (exactly one, by the artist, nothing else in its title), absent, or ask."""
    song = tokens(title)
    # The row's whole text counts too: a row's title is often not its first link's text (the artwork's
    # link has none), and "absent" must mean the song's words are nowhere in the list.
    candidates = [r for r in rows if _has_run(tokens(r["title"]), song) or _has_run(tokens(r["text"]), song)]
    if not candidates:
        return {"result": "absent", "entry": None, "candidates": [], "reasons": []}
    reasons: list[str] = []
    clean = []
    for r in candidates:
        why = []
        if not _has_run(tokens(r["title"]), song):
            why.append(f"title: the song's words are in this entry's text but its title reads {r['title']!r}")
            reasons += why
            continue
        # The row's own artist line, equal to the account's name with spaces and case ignored: the title or
        # a longer name ("DJ Neon Hearts", "Neon Hearts Collective") can hold the name's words (review 5).
        # Equality first: an account's own name may hold "&" or "and".
        shown = r.get("artist")
        if not shown:
            why.append(f"artist: {r['title']!r} shows no artist line")
        elif _compact(shown) == _compact(artist):
            pass
        elif SHARED.search(shown):
            why.append(f"credit: {r['title']!r} is shown as {shown!r}, shared with another artist")
        else:
            why.append(f"artist: {r['title']!r} is shown as {shown!r}, not {artist!r} (another artist or an alias)")
        if CREDIT.search(r["title"]):
            why.append(f"credit: {r['title']!r} credits another artist")
        rest = [t for t in tokens(r["title"]) if t not in song]
        if _version_suffix(rest, r["title"]):
            why.append(f"version: {r['title']!r} is a version of the song")
        elif rest and not CREDIT.search(r["title"]):
            why.append(f"words: {r['title']!r} has words the song's title does not")
        reasons += why
        if not why:
            clean.append(r)
    if len(candidates) == 1 and clean:
        return {"result": "listed", "entry": clean[0], "candidates": candidates, "reasons": []}
    if len(candidates) > 1:
        reasons.append(f"{len(candidates)} entries could be {title!r}")
    return {"result": "ask", "entry": None, "candidates": candidates, "reasons": reasons}


# What surrounds a line of the status block: spaces, no-break spaces and icon glyphs (private use).
PADDING = " \t\u00a0" + "".join(chr(c) for c in range(0xE000, 0xF900))
# The release's status sentence as DistroKid words it ("This single was successfully processed and
# delivered to stores."); any other line in that place is not read as a state.
STATUS_SENTENCE = re.compile(r"^this (?:single|album|ep|release)\b", re.I)
# The one sentence `live` is read from, as the live page words it (the third dry-scan pass).
DELIVERED_SENTENCE = re.compile(
    r"this (?:single|album|ep|release) was successfully processed and delivered to stores\.?", re.I)
# The status card's class (the capture's `status_class`, the whole class attribute) for each state it is
# known to name. Only the live one has been seen; another class is not guessed.
CARD_CLASSES = {"allGoodInStores": "live"}
# A status sentence that negates or defers what it names states nothing yet.
NOT_YET = re.compile(r"\b(?:not|never|yet|will|once|until|soon)\b|n't\b", re.I)


def _page_title(text: str, artist: str) -> str | None:
    """The release's title: the line above the artist's own line in the page's header."""
    lines = [x.strip() for x in text.splitlines()]
    for i, line in enumerate(lines[1:], 1):
        if _compact(line) == _compact(artist):
            return lines[i - 1] or None
    return None


def read_release(page: dict[str, Any], artist: str, today: str) -> dict[str, Any]:
    """One release's page → {verified, reason, state, release_date, upload_date, upc, isrc, stores, albumuuid}."""
    why = signed_in(page, artist)
    if why:
        return {"verified": False, "reason": why}
    text = str(page.get("text") or "")
    m = ALBUM.search(str(page.get("url") or ""))
    released = parse_date(_labelled(text, r"release date") or "")
    if not released:
        return {"verified": False, "reason": "the page shows no release date: it is not a release page"}
    upc = _labelled(text, r"(?:DistroKid\s+)?UPC")  # the live page labels it "DistroKid UPC:"
    isrc = _labelled(text, "ISRC")
    upc = upc if upc and re.fullmatch(r"\d{12,14}", upc) else None
    isrc = isrc.upper() if isrc and re.fullmatch(r"[A-Za-z]{2}[A-Za-z0-9]{3}\d{7}", isrc) else None
    status_text = page.get("status_text")
    # Where the state is read: the page's status elements; else the "Edit Release" control's status card,
    # which on the live page holds the status sentence and the control only (the live DOM of every
    # release page, 2026-12-10); never the page at large, and nothing for a capture without that field (verification 2,
    # V2-2: the lines next to the date hold the record label, whose name may read as a state). The parent
    # must hold exactly one line besides the control, and that line must read as the release's status
    # sentence ("This single …"): a parent holding the title, a banner or anything more gives no state, and
    # nor does a song title that itself reads as a state (review 6, R6-2). `live` comes only from the
    # delivered sentence itself, and a sentence that negates or defers gives none (V2-1).
    block = page.get("status_block")
    title_words = False
    if isinstance(status_text, str) and status_text.strip():
        named = [name for name, rx in STATE_WORDS if rx.search(status_text)]
    elif isinstance(block, str):
        lines = [x.strip(PADDING) for x in block.splitlines()]
        lines = [x for x in lines if x and x.lower() != "edit release"]
        line = lines[0] if len(lines) == 1 and STATUS_SENTENCE.match(lines[0]) else ""
        # The card's status class and its sentence must name the same state; only `live`'s class is known
        # (every release page of the account, 2026-12-10), so no other state is read from the card.
        known = CARD_CLASSES.get(str(page.get("status_class") or "").strip())
        if known == "live" and line and not NOT_YET.search(line) and DELIVERED_SENTENCE.fullmatch(line):
            named = ["live"]
        else:
            named = []
        title = _page_title(text, artist)
        title_words = bool(title) and any(rx.search(title) for _, rx in STATE_WORDS)
    else:
        named = []
    if not named or title_words:
        state = "unknown"  # no state shown, or none that is surely the release's: listed, so out
    elif len(named) > 1:
        # Several states named (a store's "Rejected" beside the release's "Live", a banner in the card):
        # which is the release's is not known, so it is not guessed, wherever it was read. Still listed.
        state = "unknown"
    else:
        state = named[0]
    stores = re.search(r"\bdelivered to (\d+) (?:streaming platforms and )?stores\b", text, re.I) or \
        re.search(r"\b(\d+)\s+stores?\b", text, re.I)
    store_release = None
    if re.search(r"\bsame (?:moment|time) worldwide\b|\bworldwide at the same\b", text, re.I):
        store_release = "worldwide"
    elif re.search(r"\bmidnight local\b|\blocal (?:release )?time\b", text, re.I):
        store_release = "local"
    return {"verified": True, "reason": None, "state": state, "release_date": released,
            # "Upload date:" on the live page; a bare "Upload" is its navigation link, never a label.
            "upload_date": parse_date(_labelled(text, r"(?:upload date|uploaded(?: on)?|submitted(?: on)?)") or ""),
            "upc": upc, "isrc": isrc, "stores": int(stores.group(1)) if stores else None,
            "store_release": store_release, "albumuuid": m.group(1) if m else None}

