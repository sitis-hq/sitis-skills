// Runs references/distrokid-capture.js in node over a small stand-in DOM described in JSON, and prints its
// result. Only what the snippet uses is modelled: elements, their text, links, `contains`, `innerText`
// (inline children joined as they are, blocks on lines of their own), `tagName`, element `children` and
// `querySelectorAll`.
const fs = require("fs");
const [snippetPath, pagePath] = process.argv.slice(2);

const build = (node, parent) => {
  if (typeof node === "string") return { text: node, parentElement: parent, isText: true };
  const el = { tag: node.tag || "div", tagName: (node.tag || "div").toUpperCase(), inline: ["b", "i", "span", "strong", "em", "a"].includes(node.tag),
    href: node.href, className: node.class || "", id: node.id || "", parentElement: parent, kids: [] };
  el.kids = (node.children || []).map((c) => build(c, el));
  return el;
};
const textOf = (el) => {
  if (el.isText) return el.text;
  let out = "";
  for (const k of el.kids) {
    const t = textOf(k);
    if (!t) continue;
    if (!k.isText && !k.inline && out && !out.endsWith("\n")) out += "\n";
    out += t;
    if (!k.isText && !k.inline) out += "\n";
  }
  return out.replace(/\n+$/, "").replace(/\n{2,}/g, "\n");
};
// One simple selector: tag, "#id" and ".class" parts, e.g. "a#js-review-album-button" or ".message-section".
const simple = (sel) => {
  const m = sel.trim().match(/^([a-z]*)((?:#[\w-]+)?)((?:\.[\w-]+)*)$/i);
  if (!m) throw new Error(`selector not modelled: ${sel}`);
  const classes = m[3] ? m[3].slice(1).split(".") : [];
  return (e) => (!m[1] || e.tag === m[1].toLowerCase()) && (!m[2] || e.id === m[2].slice(1))
    && classes.every((c) => e.className.split(/\s+/).includes(c));
};
const all = (el) => el.kids.filter((k) => !k.isText).flatMap((k) => [k, ...all(k)]);
const decorate = (el) => {
  if (el.isText) return;
  Object.defineProperty(el, "innerText", { get: () => textOf(el) });
  el.contains = (other) => { for (let n = other; n; n = n.parentElement) if (n === el) return true; return false; };
  el.querySelectorAll = (sel) => all(el).filter((e) => (sel.includes("a[href]") ? e.tag === "a" && e.href :
    sel.includes("status") ? /status/i.test(e.className + e.id) :
    ["button, a", "a, button"].includes(sel) ? ["a", "button"].includes(e.tag) :
    sel === "*" ? true : simple(sel)(e)));
  el.getAttribute = () => null;
  el.children = el.kids.filter((k) => !k.isText);
  el.kids.forEach(decorate);
};
const page = JSON.parse(fs.readFileSync(pagePath, "utf8"));
const body = build({ tag: "body", children: page.body }, null);
decorate(body);
const texts = (el) => el.kids.flatMap((k) => (k.isText ? [{ textContent: k.text, parentElement: el }] : texts(k)));
global.document = {
  body,
  querySelectorAll: (sel) => body.querySelectorAll(sel),
  createTreeWalker: (scope) => {
    const nodes = texts(scope);
    let i = -1;
    return { nextNode: () => nodes[++i] || null };
  },
};
global.location = { href: page.url || "https://distrokid.com/mymusic/" };
global.performance = { getEntriesByType: () => [{ responseStatus: 200 }] };
global.NodeFilter = { SHOW_TEXT: 4 };
const fn = eval(fs.readFileSync(snippetPath, "utf8"));
process.stdout.write(JSON.stringify(fn()));
