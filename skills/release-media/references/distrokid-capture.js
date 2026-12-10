// What the distributor's page shows, captured for `cmr.py scan distrokid` (navigation, the one press of
// My Music's "Show all releases", and paging: nothing else is clicked, typed or submitted). Run it with the browser tool's evaluate on each My Music
// page, in order, and on the release's page, once the page has finished loading; save each result as a
// JSON file and pass them with --list-file / --release-file.
//
// Result: {url, status, text, rows: [{href, link_text, text}], has_next, toggle_text, status_text}
//   status       the page's HTTP status as the navigation timing reports it (0 when the browser does not
//                say); the parser takes 4xx and 5xx as "not read", never as "not listed"
//   rows         one per release: for each albumuuid, its link with text when it has one (the artwork's
//                link has none), and the text of the largest element around it that holds no other
//                release's link, so a row's text is that release's and only its. On My Music the link's
//                text is the title, the format and the artist on three lines; the parser takes the title
//                from the first
//   has_next     a next-page or "Load more" control exists: the list is not whole while one does
//   toggle_text  the words of the list's own button (`button#show-all-btn`, or a button that reads
//                "Show all releases" / "Show fewer releases"). My Music states no count of releases;
//                the parser takes the list as whole only when this reads "Show fewer releases", that is
//                once "Show all releases" was pressed (lib/release_media/distrokid.py, WORDING)
//   status_text  the text of the page's status elements (class or id naming a status), where a release
//                page may show its state
//   release_block  on a release page, the text of its header card: the smallest element around the
//                "Release date" line that also holds the "Edit Release" control. The live page shows the
//                release's state there as a sentence ("successfully processed and delivered to stores")
//                some lines below the date; the parser reads a state from the status elements, else from
//                this card, never from the page at large, whose banners name other states. A card over
//                1,500 characters or holding the site's navigation is returned as "" (no card)
() => {
  // The same album ids the parser reads (lib/release_media/distrokid.py, ALBUM).
  const album = /albumuuid=([A-Za-z0-9-]{8,64})/;
  const idOf = (a) => a.href.match(album)[1].toLowerCase();
  const links = [...document.querySelectorAll("a[href]")].filter((a) => album.test(a.href));
  const byId = new Map();
  for (const link of links) {
    const id = idOf(link);
    const had = byId.get(id);
    if (!had || (!(had.innerText || "").trim() && (link.innerText || "").trim())) byId.set(id, link);
  }
  const rows = [];
  for (const [id, link] of byId) {
    let block = link;
    for (let up = link.parentElement; up && up !== document.body; up = up.parentElement) {
      const others = [...up.querySelectorAll("a[href]")].some((a) => album.test(a.href) && idOf(a) !== id);
      if (others) break;
      block = up;
    }
    rows.push({ href: link.href, link_text: (link.innerText || "").trim(), text: (block.innerText || "").trim() });
  }
  // The list's button: one element whose words change when it is pressed, so its words say whether every
  // release is shown. Found by its id, or by those words when the id changes.
  const toggle = [...document.querySelectorAll("button, a")].find((el) => el.id === "show-all-btn"
    || /^\s*show\s+(?:all|fewer)\s+releases\s*$/i.test(el.innerText || ""));
  const nav = performance.getEntriesByType("navigation")[0];
  const next = [...document.querySelectorAll("a, button")].some((el) => {
    const label = `${el.innerText || ""} ${el.getAttribute("aria-label") || ""} ${el.getAttribute("rel") || ""}`;
    const isNext = /\bnext\b|›|»|load more|show more|see more/i.test(label);
    return isNext && !el.disabled && el.getAttribute("aria-disabled") !== "true";
  });
  const statusText = [...document.querySelectorAll("[class*='status' i], [id*='status' i]")]
    .map((el) => (el.innerText || "").trim())
    .filter((t) => t && t.length < 200)
    .join("\n");
  // The release page's header card, found by the page's structure rather than by a count of lines: the
  // smallest element around a shown "Release date" element that holds "Edit Release". A card that is too
  // large, or holds the site's navigation, is the page at large with its banners, so it is no card and the
  // state stays unknown (review 6, R6-2).
  const CARD_MAX_CHARS = 1500;
  const all = [...document.querySelectorAll("*")];
  const shown = (el) => el.offsetParent !== null || el.getClientRects === undefined;
  const dateEl = all.find((el) => /^\s*release date\b/i.test(el.innerText || "") && shown(el)
    && ![...el.querySelectorAll("*")].some((k) => /^\s*release date\b/i.test(k.innerText || "")));
  let card = null;
  for (let up = dateEl; up && up !== document.body; up = up.parentElement) {
    if ([...up.querySelectorAll("button, a")].some((b) => /^\s*edit release\s*$/i.test(b.innerText || ""))) {
      card = up;
      break;
    }
  }
  if (card && ((card.innerText || "").length > CARD_MAX_CHARS
      || [...card.querySelectorAll("a[href]")].some((a) => /\/mymusic\b/i.test(a.href)))) {
    card = null;
  }
  return {
    url: location.href,
    status: (nav && nav.responseStatus) || 0,
    text: document.body ? document.body.innerText : "",
    rows,
    has_next: next,
    toggle_text: toggle ? (toggle.innerText || "").trim() : "",
    status_text: statusText,
    release_block: card ? (card.innerText || "").trim() : "",
  };
}
