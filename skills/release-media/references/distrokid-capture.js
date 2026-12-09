// What the distributor's page shows, captured for `cmr.py scan distrokid` (navigation only: nothing is
// clicked, typed or submitted but a next page). Run it with the browser tool's evaluate on each My Music
// page, in order, and on the release's page, once the page has finished loading; save each result as a
// JSON file and pass them with --list-file / --release-file.
//
// Result: {url, status, text, rows: [{href, link_text, text}], has_next, count_text, status_text}
//   status       the page's HTTP status as the navigation timing reports it (0 when the browser does not
//                say); the parser takes 4xx and 5xx as "not read", never as "not listed"
//   rows         one per release: for each albumuuid, its link with text when it has one (the artwork's
//                link has none), and the text of the largest element around it that holds no other
//                release's link, so a row's text is that release's and only its
//   has_next     a next-page or "Load more" control exists; the parser never takes a list as whole
//                without its stated count, whatever this says
//   count_text   the text at the list's own element: inside the nearest element holding every row, and
//                beside it, but outside every row; the parser reads the list's count only here
//   status_text  the text of the page's status elements (class or id naming a status), where a release
//                page shows its state; the parser reads a state only there or next to the release date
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
    rows.push({ href: link.href, link_text: (link.innerText || "").trim(), text: (block.innerText || "").trim(), block });
  }
  // The list's own element: the nearest one holding every row. Its count sits in it or next to it,
  // outside the rows (a number anywhere else on the page is not the list's). With one release its block
  // climbs to the page, so the row is then its link's nearest element that holds more than the link,
  // and the list is that row's parent.
  let rowBlocks = rows.map((r) => r.block);
  if (rows.length === 1) {
    let tight = [...byId.values()][0];
    while (tight.parentElement && tight.parentElement !== document.body
           && tight.parentElement.querySelectorAll("*").length <= tight.querySelectorAll("*").length + 1) {
      tight = tight.parentElement;
    }
    rowBlocks = [tight.parentElement && tight.parentElement !== document.body ? tight.parentElement : tight];
  }
  let list = rowBlocks[0] || null;
  while (list && !rowBlocks.every((b) => list.contains(b))) list = list.parentElement;
  if (list && rows.length === 1 && list.parentElement) list = list.parentElement;
  const scope = list && list.parentElement ? list.parentElement : list;
  // Each element's whole text, so a count split by inline markup ("You have <b>59</b> releases") is one
  // line; an element holding a release's link, or inside a row, is not the count's.
  const countLines = [];
  if (scope) {
    const inRow = (el) => rowBlocks.some((b) => b.contains(el));
    const holdsRow = (el) => [...el.querySelectorAll("a[href]")].some((a) => album.test(a.href));
    for (const el of scope.querySelectorAll("*")) {
      if (inRow(el) || holdsRow(el)) continue;
      const t = (el.innerText || "").trim();
      if (t && t.length < 120 && !t.includes("\n") && !countLines.includes(t)) countLines.push(t);
    }
  }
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
  return {
    url: location.href,
    status: (nav && nav.responseStatus) || 0,
    text: document.body ? document.body.innerText : "",
    rows: rows.map(({ href, link_text, text }) => ({ href, link_text, text })),
    has_next: next,
    count_text: countLines.join("\n"),
    status_text: statusText,
  };
}
