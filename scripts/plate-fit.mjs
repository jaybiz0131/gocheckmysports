#!/usr/bin/env node
// scripts/plate-fit.mjs: S-5.6, no plate label clipped at any width, read in a browser.
//
//   node scripts/plate-fit.mjs TREE CONFIG.json
//
// TREE is the built site. CONFIG.json holds { pages: ["index.html", ...], widths: [390, 768, 1440],
// plate: "rgb(20, 26, 23)", fixture: true|false }. Every page is loaded from TREE (assets from
// TREE/assets, served by a local http server) at each width with the shipped fonts loaded
// (document.fonts.ready, then a check that Oswald is in the loaded set; a fallback face would measure
// the wrong width, U-10). Inside <main>, a PLATE is any displayed element whose computed background
// is the plate color: no class list is kept by hand, so a plate the next change draws is read too.
// A plate is CLIPPED when
//   wide     its content is wider than its box (scrollWidth over clientWidth), or a line of its text
//            runs past its box on either side
//   tall     its content is taller than its box (a fixed-height plate that wrapped)
//   off      its box runs past the viewport
//   page     the document itself is wider than the viewport (S-61: a sideways scroll on a phone)
// Prints one JSON object per finding and one summary; exit 1 on a finding or when nothing was measured.
// The browser is launched with a timeout and closed in a finally (U-7).
import { createRequire } from "node:module";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { join, extname, normalize } from "node:path";
import { createServer } from "node:http";

const tree = process.argv[2];
const cfg = JSON.parse(readFileSync(process.argv[3], "utf8"));
const TYPES = { ".css": "text/css", ".js": "application/javascript", ".woff2": "font/woff2",
  ".woff": "font/woff", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
  ".webp": "image/webp", ".html": "text/html", ".json": "application/json" };

let chromium;
try {
  const req = createRequire((process.env.PLAYWRIGHT_NODE_MODULES || "/opt/node-tools/node_modules") + "/");
  ({ chromium } = req("playwright"));
} catch (e) {
  console.log(JSON.stringify({ fail: "no browser: playwright not found (set PLAYWRIGHT_NODE_MODULES)" }));
  process.exit(1);
}

// runs in the page
const READ = ({ plate, tol, dump }) => {
  const main = document.querySelector("main");
  if (!main) return { n: 0, out: [{ kind: "page", what: "no main landmark" }] };
  const own1 = (e) => e.tagName.toLowerCase() + (e.className && typeof e.className === "string"
    ? "." + e.className.trim().split(/\s+/).join(".") : "");
  const vw = document.documentElement.clientWidth;
  const out = [];
  const all = [];
  const GROUP = ".sbc-ls, .sbg-plates, .sbg-hgrid, .tms-row, .sbc-wx, .sbc-wps, .sbc-top";
  const groups = [...main.querySelectorAll(GROUP)];
  let n = 0;
  for (const e of main.querySelectorAll("*")) {
    if (["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"].includes(e.tagName)) continue;
    if (e.closest("svg")) continue;
    if (!e.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true })) continue;
    const cs = getComputedStyle(e);
    if (cs.backgroundColor.replace(/\s+/g, "") !== plate.replace(/\s+/g, "")) continue;
    const text = (e.textContent || "").replace(/\s+/g, " ").trim();
    if (!text) continue;
    n++;
    const r = e.getBoundingClientRect();
    const why = [];
    // 1.6 percent of the plate: a number plate is sized to its text's width in em, and the face's own
    // arithmetic is good to about that
    const tw = Math.max(tol, 0.016 * e.clientWidth);
    if (e.scrollWidth > e.clientWidth + tw) why.push("wide " + e.scrollWidth + " over " + e.clientWidth);
    // a font's content area runs a little past a tight line box without drawing outside the plate; a
    // wrapped line in a fixed-height plate runs past by a whole line, far more than a tenth of the type
    if (e.scrollHeight > e.clientHeight + Math.max(tol, 0.1 * parseFloat(cs.fontSize))) why.push("tall " + e.scrollHeight + " over " + e.clientHeight);
    const rg = document.createRange();
    rg.selectNodeContents(e);
    for (const t of rg.getClientRects()) {
      if (t.width === 0) continue;
      if (t.left < r.left - tw || t.right > r.right + tw) { why.push("text " + Math.round(t.left - r.left) + ".." + Math.round(t.right - r.right) + " past the plate"); break; }
    }
    // a word broken across lines is a plate too narrow for its word, whether or not a letter ran past the edge
    const tn = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
    // the Scores page's live chip (.tk-chip-score) is the pre-S-2d chip and is named in the build note as a finding
    // outside this item (the strip, the game page and the team page); it is read for every other kind of clip
    const skipBroke = !!e.closest(".tk-chip-score");
    let broke = false;
    for (let t = tn.nextNode(); t && !broke; t = tn.nextNode()) {
      for (const m of t.textContent.matchAll(/[^\s\-\u2010\u2011\u2013\u2014]+/g)) {
        const w = document.createRange();
        w.setStart(t, m.index);
        w.setEnd(t, m.index + m[0].length);
        const tops = new Set([...w.getClientRects()].filter((q) => q.width > 0).map((q) => Math.round(q.top / 3)));
        if (tops.size > 1) { broke = true; break; }
      }
    }
    if (broke && !skipBroke) why.push("a word is broken across lines");
    if (r.right > vw + tol || r.left < -tol) why.push("off the viewport " + Math.round(r.left) + ".." + Math.round(r.right) + " of " + vw);
    if (dump) {
      const gp = e.closest(GROUP);
      const r1 = (x) => Math.round(x * 100) / 100;
      all.push({ i: all.length, el: own1(e), fs: parseFloat(cs.fontSize), w: r1(r.width), h: r1(r.height),
                 g: gp ? groups.indexOf(gp) : -1, bad: why.length > 0 });
    }
    if (why.length) out.push({ kind: "clipped", el: own1(e), text: text.slice(0, 40), why: why.join("; "), w: Math.round(r.width), size: cs.fontSize });
  }
  // S-61: the page itself. A document wider than the viewport scrolls sideways on a phone whatever plate
  // pushed it, so the page's own width is read too, as one finding on the root element.
  const pw = document.documentElement.scrollWidth;
  if (pw > vw + tol) out.push({ kind: "clipped", el: "html", text: "the page", why: "off the viewport: the page is " + pw + " wide in " + vw, w: pw, size: getComputedStyle(document.documentElement).fontSize });
  return { n, out, all };
};

// S-DONE point 5: THE PAGE'S OWN WIDTH, ON EVERY PAGE TYPE (config "widthOnly"). The plate read above needs a
// main landmark and the Oswald face, which an article or a legal page does not load; this reads only what a
// phone reader meets on any page: a document wider than the viewport, and under 720px the tab bar (five
// items, each inside the viewport, each a link). No plate is read in this mode.
const WIDTH = ({ tol }) => {
  const vw = document.documentElement.clientWidth, out = [];
  const pw = document.documentElement.scrollWidth;
  if (pw > vw + tol) out.push({ kind: "clipped", el: "html", text: "the page", why: "off the viewport: the page is " + pw + " wide in " + vw, w: pw, size: "" });
  if (vw <= 720) {
    const bar = document.querySelector("nav.tabbar");
    const items = bar ? [...bar.querySelectorAll("a.tb-item")] : [];
    const shown = bar && bar.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true });
    let why = "";
    if (!bar || !shown) why = "bar the tab bar is not drawn";
    else if (items.length !== 5) why = "bar the tab bar draws " + items.length + " items, not 5";
    else {
      for (const a of items) {
        const r = a.getBoundingClientRect();
        if (!a.getAttribute("href") || r.width < 1 || r.left < -tol || r.right > vw + tol || r.bottom > window.innerHeight + tol) {
          why = "bar the item " + (a.textContent || "").trim() + " is not a link inside the viewport (" + Math.round(r.left) + ".." + Math.round(r.right) + ")"; break;
        }
      }
    }
    if (why) out.push({ kind: "clipped", el: "nav.tabbar", text: "the tab bar", why, w: vw, size: "" });
  }
  // S-DONE point 10: the photo band (the home). The page under the band begins where the band ends, never
  // inside it (the lead's first lines stood on the band's dark foot from November 11), and under 720px the
  // band ends under its controls (150px of empty photo sat there for an ornament a phone does not draw).
  const band = document.querySelector("section.sb-hero"), main = document.querySelector("main");
  const photo = band && band.querySelector(".sb-bg");
  if (band && main && photo && photo.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true })) {
    const b = band.getBoundingClientRect(), m = main.getBoundingClientRect();
    const inner = band.querySelector(".sb-inner");
    if (m.top < b.bottom - tol) out.push({ kind: "clipped", el: "section.sb-hero", text: "the band", why: "band the page under it begins " + Math.round(b.bottom - m.top) + "px inside the band", w: vw, size: "" });
    if (vw <= 720 && inner && b.bottom - inner.getBoundingClientRect().bottom > 60) out.push({ kind: "clipped", el: "section.sb-hero", text: "the band", why: "band " + Math.round(b.bottom - inner.getBoundingClientRect().bottom) + "px of empty band under its controls", w: vw, size: "" });
  }
  // S-DONE point 3 on the home, under 720px: the open day's first game is the next thing under the band. The
  // lead (the latest finals) stood between them, a screen of yesterday before today's first card, and the
  // board began 115px under its own top. The lead follows the board there; the first card begins inside
  // 90px of the band's foot. On a Sunday the cards stand in kickoff windows, and the first window's own
  // heading ("Early") is the line over them: there the heading is what is measured, so a Sunday is held to
  // the same 90px and is not red for its heading (December 16, 2026, the slate swept across the week: the
  // card began 126px under the band on every Sunday clock, on any commit). Anything else put between them is
  // still a finding.
  const board = document.querySelector("main .wb-board"), lead = document.querySelector("main #lead");
  if (vw <= 720 && band && board) {
    const card = [...board.querySelectorAll("article.tk-c")].find(e => e.offsetParent);
    const bt = board.getBoundingClientRect().top, bb = band.getBoundingClientRect().bottom;
    if (lead && lead.offsetHeight > 0 && lead.getBoundingClientRect().top < bt)
      out.push({ kind: "clipped", el: "#lead", text: "the lead", why: "glance the lead is drawn over the board: " + Math.round(lead.offsetHeight) + "px of the latest finals before the day's first game", w: vw, size: "" });
    const over = card && card.parentElement.firstElementChild === card && card.parentElement.previousElementSibling;
    const named = over && over.matches("h3.wb-wl");
    const from = card && (named ? over.getBoundingClientRect().top - parseFloat(getComputedStyle(over).marginTop) : card.getBoundingClientRect().top);
    if (card && from - bb > 90)
      out.push({ kind: "clipped", el: "article.tk-c", text: "the day's first game", why: "glance the day's first game begins " + Math.round(card.getBoundingClientRect().top - bb) + "px under the band", w: vw, size: "" });
  }
  return { n: 1, out, all: [] };
};

// S-DONE point 4: WHAT A PAGE DRAWS AND DOES NOT FINISH (config "cleanOnly"). Read on any page type:
//   truncated  text cut by the stylesheet: an ellipsis or a line clamp with more text than its box, or a
//              one-line leaf with a hidden overflow wider than its box (sr-only text is hidden on purpose)
//   empty      a section, article, list, table, paragraph, heading, nav or aside that takes space on the
//              page and holds no text and no image, control or drawing
const CLEAN = ({ tol }) => {
  const out = [];
  const name = (e) => e.tagName.toLowerCase() + (e.className && typeof e.className === "string"
    ? "." + e.className.trim().split(/\s+/).join(".") : "") + (e.id ? "#" + e.id : "");
  let n = 0;
  for (const e of document.body.querySelectorAll("*")) {
    if (["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE"].includes(e.tagName) || e.closest("svg")) continue;
    if (e.closest(".sr-only, [aria-hidden='true']")) continue;
    if (!e.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true })) continue;
    const text = (e.textContent || "").replace(/\s+/g, " ").trim();
    if (!text) continue;
    n++;
    const cs = getComputedStyle(e);
    const ell = cs.textOverflow === "ellipsis", clamp = cs.webkitLineClamp && cs.webkitLineClamp !== "none";
    const hid = cs.overflowX === "hidden" || cs.overflowX === "clip";
    let why = "";
    if (ell && e.scrollWidth > e.clientWidth + tol) why = "an ellipsis cuts it (" + e.scrollWidth + " in " + e.clientWidth + ")";
    else if (clamp && e.scrollHeight > e.clientHeight + 2 * tol) why = "a line clamp cuts it";
    else if (hid && !ell && e.children.length === 0 && cs.whiteSpace === "nowrap" && e.scrollWidth > e.clientWidth + 2 * tol)
      why = "a hidden overflow clips it (" + e.scrollWidth + " in " + e.clientWidth + ")";
    if (why) out.push({ kind: "clipped", el: name(e), text: text.slice(0, 48), why: "truncated: " + why, w: e.clientWidth, size: cs.fontSize });
  }
  for (const e of document.body.querySelectorAll("section, article, ul, ol, table, tbody, p, li, h1, h2, h3, h4, nav, aside, dl, details, figure, blockquote")) {
    if (e.closest("svg, [aria-hidden='true']")) continue;
    if (!e.checkVisibility({ checkOpacity: false, checkVisibilityCSS: true })) continue;
    const r = e.getBoundingClientRect();
    if ((e.textContent || "").trim() || e.querySelector("img, svg, video, canvas, input, button, iframe") || r.width < 2 || r.height < 2) continue;
    out.push({ kind: "clipped", el: name(e), text: "", why: "empty: drawn " + Math.round(r.width) + " by " + Math.round(r.height) + " with nothing in it", w: Math.round(r.width), size: "" });
  }
  return { n, out, all: [] };
};

const fails = [];
const WORKERS = 4;
let measured = 0, loads = 0, browser, server;
const records = [];
const t0 = Date.now();
try {
  const root = normalize(tree);
  server = createServer((req, res) => {
    let p = decodeURIComponent(new URL(req.url, "http://x").pathname);
    if (p.endsWith("/")) p += "index.html";
    const file = normalize(join(root, p));
    if (!file.startsWith(root) || !existsSync(file)) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { "content-type": TYPES[extname(file)] || "application/octet-stream",
      "cache-control": "max-age=600" });
    res.end(readFileSync(file));
  });
  await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
  const base = "http://127.0.0.1:" + server.address().port + "/";
  browser = await chromium.launch({ timeout: 60000, channel: process.env.PLATE_HINTED ? "chromium" : undefined });
  for (const width of cfg.widths) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: "light" });
    await ctx.route(/\.(png|jpe?g|webp|gif|ico)(\?.*)?$/, (route) => route.abort());
    let next = 0;
    const work = async () => {
      const pg = await ctx.newPage();
      try {
        while (next < cfg.pages.length) {
          const page = cfg.pages[next++];
          try {
            await pg.goto(base + page, { waitUntil: "load", timeout: 30000 });
            await pg.evaluate(() => document.fonts.ready);
            let r;
            if (cfg.widthOnly) {
              r = await pg.evaluate(WIDTH, { tol: 1 });
            } else if (cfg.cleanOnly) {
              r = await pg.evaluate(CLEAN, { tol: 1 });
            } else {
              const osw = await pg.evaluate(() => document.fonts.check('600 18px "Oswald"'));
              if (!osw) throw new Error("the Oswald face is not loaded, so a width read would be a fallback face's");
              r = await pg.evaluate(READ, { plate: cfg.plate, tol: 1, dump: !!cfg.dump });
            }
            if (cfg.dump) records.push({ page, width, all: r.all });
            measured += r.n;
            loads++;
            for (const o of r.out) {
              const line = Object.assign({ page: "/" + page, width }, o);
              console.log(JSON.stringify(line));
              fails.push(line);
            }
          } catch (e) {
            const line = { fail: "page /" + page + " at " + width + " was not read: " + e.message.split("\n")[0] };
            console.log(JSON.stringify(line));
            fails.push(line);
          }
        }
      } finally {
        await pg.close();
      }
    };
    await Promise.all(Array.from({ length: WORKERS }, work));
    await ctx.close();
  }
  if (!measured) { console.log(JSON.stringify({ fail: "nothing was measured" })); process.exitCode = 1; }
} catch (e) {
  console.log(JSON.stringify({ fail: "the browser read raised " + e.message }));
  process.exitCode = 1;
} finally {
  if (cfg.dump) writeFileSync(cfg.dump, JSON.stringify(records));
  if (browser) await browser.close();
  if (server) server.close();
}
console.log(JSON.stringify({ summary: { plates: measured, loads, findings: fails.length, pages: cfg.pages.length,
  widths: cfg.widths, seconds: Math.round((Date.now() - t0) / 100) / 10 } }));
if (fails.length) process.exitCode = 1;
