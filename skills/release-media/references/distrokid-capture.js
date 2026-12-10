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
//   status_text  the text of the page's status elements (class or id naming a status), for the record:
//                no real release page has shown its state there, so the parser reads no state from it
//   status_block on a release page, the text of its status card: the `.message-section` closest around the
//                one "Edit Release" control (`#js-review-album-button`). DistroKid's live release pages
//                (all of the account's, read 2026-12-10) put the status sentence ("This single was
//                successfully processed and delivered to stores.") and the control there, in
//                `div.message-section.card`, about 80 characters. Without that class, the first ancestor of
//                the control holding more text than it. "" when the control is missing or not unique, or
//                the text is over 300 characters
//   status_class the class of the card's status child (the child that is not `#editReleaseDiv`; live:
//                "allGoodInStores"); "" without a card or with other than one such child. The parser reads
//                `live` only when this class and the sentence agree, and no other state from either
//   status_path  for up to five ancestors of the control, from its parent up: tag, id, class and text length,
//                never text, so a capture shows the page's nesting when the card is not found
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
  // The release's status card, by DistroKid's own structure; the text walk-up is only for a page without
  // the card's class. A control that is not unique, or a text over the bound, gives nothing.
  const STATUS_MAX_CHARS = 300;
  const classOf = (el) => (typeof el.className === "string" ? el.className : "").trim();
  const controls = [...document.querySelectorAll("#js-review-album-button")];
  const control = controls.length === 1 ? controls[0] : null;
  let card = null;
  let cardByClass = false;
  for (let up = control && control.parentElement; up && up !== document.body; up = up.parentElement) {
    if (classOf(up).split(/\s+/).includes("message-section")) { card = up; cardByClass = true; break; }
  }
  if (control && !card) {
    const own = (control.innerText || "").trim();
    for (let up = control.parentElement; up && up !== document.body; up = up.parentElement) {
      if ((up.innerText || "").trim() !== own) { card = up; break; }
    }
  }
  const cardText = card ? (card.innerText || "").trim() : "";
  const statusBlock = card && cardText.length <= STATUS_MAX_CHARS ? cardText : "";
  const statusKids = statusBlock && cardByClass ? [...card.children].filter((k) => k.id !== "editReleaseDiv") : [];
  const statusClass = statusKids.length === 1 ? classOf(statusKids[0]) : "";
  const statusPath = [];
  for (let up = control && control.parentElement; up && up !== document.body && statusPath.length < 5;
    up = up.parentElement) {
    statusPath.push({ tag: (up.tagName || "").toLowerCase(), id: up.id || "", class: classOf(up),
      text_length: (up.innerText || "").length });
  }
  return {
    url: location.href,
    status: (nav && nav.responseStatus) || 0,
    text: document.body ? document.body.innerText : "",
    rows,
    has_next: next,
    toggle_text: toggle ? (toggle.innerText || "").trim() : "",
    status_text: statusText,
    status_block: statusBlock,
    status_class: statusClass,
    status_path: statusPath,
  };
}
