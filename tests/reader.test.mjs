import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const {
  normalizePrefs, nextUnrated, chooseView, tldrText, withRead, barsAfterScroll,
  progressEligible, scrollProgress, rebuildArticle,
  DEFAULT_PREFS, SIZES, TLDR_MAX, BARS_HIDE_PX, BARS_SHOW_PX,
} = require("../reader.js");

test("prefs fall back to defaults field by field", () => {
  assert.deepEqual(normalizePrefs(null), DEFAULT_PREFS);
  assert.deepEqual(normalizePrefs("not json"), DEFAULT_PREFS);
  assert.deepEqual(normalizePrefs([1, 2]), DEFAULT_PREFS);
  assert.deepEqual(normalizePrefs({ size: 3, width: "wide", font: "serif", theme: "dark" }),
    { size: 3, width: "wide", font: "serif", theme: "dark" });
  assert.deepEqual(normalizePrefs('{"size":0,"theme":"light"}'),
    { size: 0, width: "medium", font: "sans", theme: "light" });
  assert.deepEqual(normalizePrefs({ size: SIZES.length, width: "toString", font: "comic", theme: "sepia" }),
    DEFAULT_PREFS);
  assert.equal(normalizePrefs({ size: 1.5 }).size, DEFAULT_PREFS.size);
  assert.equal(normalizePrefs({ size: "2" }).size, DEFAULT_PREFS.size);
});

test("next unrated story from the first, middle, and last story", () => {
  const ids = ["a", "b", "c", "d"];
  const rated = { b: 1, c: -1 };
  const isRated = (id) => Boolean(rated[id]);
  assert.equal(nextUnrated(ids, -1, isRated), 0);
  assert.equal(nextUnrated(ids, 0, isRated), 3);
  assert.equal(nextUnrated(ids, 3, isRated), -1);
  assert.equal(nextUnrated(ids, 0, () => true), -1);
  assert.equal(nextUnrated([], -1, isRated), -1);
  assert.equal(nextUnrated(ids, undefined, isRated), 0);
});

test("view choice follows the answer and the Original toggle", () => {
  const article = { title: "T", html: "<p>Hi</p>" };
  assert.equal(chooseView(null), "link");
  assert.equal(chooseView("oops"), "link");
  assert.equal(chooseView({ view: "reader", frame: true, article }), "reader");
  assert.equal(chooseView({ view: "reader", frame: true, article }, true), "frame");
  assert.equal(chooseView({ view: "reader", frame: false, article }, true), "reader");
  assert.equal(chooseView({ view: "frame", frame: true, reason: "paywall" }), "frame");
  assert.equal(chooseView({ view: "link", frame: false, reason: "blocked" }), "link");
  assert.equal(chooseView({ view: "reader", frame: false, article: { html: 3 } }), "link");
  assert.equal(chooseView({ view: "link", frame: "true" }), "link");
});

test("the TL;DR is one trimmed line, or nothing", () => {
  assert.equal(tldrText({ tldr: "  Spacing gives\n each line   room.  " }), "Spacing gives each line room.");
  assert.equal(tldrText({ tldr: "" }), "");
  assert.equal(tldrText({ tldr: "   " }), "");
  assert.equal(tldrText({ tldr: 42 }), "");
  assert.equal(tldrText({ tldr: ["Hi"] }), "");
  assert.equal(tldrText({ html: "<p>Hi</p>" }), "");
  assert.equal(tldrText(null), "");
  assert.equal(tldrText("Hi"), "");
  const paragraph = "This sentence is about as long as one in a TL;DR paragraph. ".repeat(5).trim();
  assert.equal(tldrText({ tldr: paragraph }), paragraph);
  const long = tldrText({ tldr: "word ".repeat(400) });
  assert.equal(long, "word ".repeat(239) + "word\u2026");
  assert.equal(long.length, TLDR_MAX);
});

test("?read= is set and cleared without touching other params", () => {
  assert.equal(withRead("", "abc123abc123"), "?read=abc123abc123");
  assert.equal(withRead("?tab=saved", "abc123abc123"), "?tab=saved&read=abc123abc123");
  assert.equal(withRead("?read=old&tab=saved", "new"), "?read=new&tab=saved");
  assert.equal(withRead("?read=old&tab=saved", ""), "?tab=saved");
  assert.equal(withRead("?read=old", null), "");
});

const EDGES = { top: 56, end: false };

test("bars hide once reading moves down past the top bar", () => {
  let s = { hidden: false, lastY: 0, travel: 0 };
  s = barsAfterScroll(s, 50, EDGES);
  assert.equal(s.hidden, false);
  s = barsAfterScroll(s, 70, EDGES);
  assert.equal(s.hidden, true);
  assert.equal(barsAfterScroll({ hidden: false, lastY: 0, travel: 0 }, 900, EDGES).hidden, true);
  const shown = { hidden: false, lastY: 500, travel: -80 };
  assert.equal(barsAfterScroll(shown, 500 + BARS_HIDE_PX - 1, EDGES).hidden, false);
  assert.equal(barsAfterScroll(shown, 500 + BARS_HIDE_PX, EDGES).hidden, true);
});

test("bars come back about two lines up, at the top, and at the end", () => {
  const hidden = { hidden: true, lastY: 800, travel: 300 };
  assert.equal(barsAfterScroll(hidden, 800, EDGES).hidden, true);
  assert.equal(barsAfterScroll(hidden, 800 - BARS_SHOW_PX + 1, EDGES).hidden, true);
  assert.equal(barsAfterScroll(hidden, 800 - BARS_SHOW_PX, EDGES).hidden, false);
  assert.equal(barsAfterScroll(hidden, 40, EDGES).hidden, false);
  assert.equal(barsAfterScroll(hidden, -20, EDGES).hidden, false);
  assert.equal(barsAfterScroll(hidden, 820, { top: 56, end: true }).hidden, false);
});

test("a change of direction starts the count again", () => {
  let s = { hidden: true, lastY: 800, travel: 300 };
  s = barsAfterScroll(s, 760, EDGES);
  assert.deepEqual(s, { hidden: true, lastY: 760, travel: -40 });
  s = barsAfterScroll(s, 770, EDGES);
  assert.equal(s.travel, 10);
  s = barsAfterScroll(s, 730, EDGES);
  assert.deepEqual(s, { hidden: true, lastY: 730, travel: -40 });
  s = barsAfterScroll(s, 700, EDGES);
  assert.deepEqual(s, { hidden: false, lastY: 700, travel: -70 });
});

test("progress shows only when article content overflows the scroller", () => {
  assert.equal(progressEligible({ minutes: 5 }, 2000, 800), true);
  assert.equal(progressEligible({ minutes: 1 }, 2000, 800), true);
  assert.equal(progressEligible({ minutes: 12 }, 800, 800), false);
  assert.equal(progressEligible({ minutes: 12 }, 801, 800), false);
  assert.equal(progressEligible({ minutes: 12 }, 802, 800), true);
  assert.equal(progressEligible({ html: "<p>Hi</p>" }, 2000, 800), true);
  assert.equal(progressEligible(null, 2000, 800), false);
  assert.equal(progressEligible("Hi", 2000, 800), false);
  assert.equal(progressEligible({ minutes: 5 }, NaN, 800), false);
});

test("scroll progress is 0–1 from the scroller metrics", () => {
  assert.equal(scrollProgress(0, 2000, 800), 0);
  assert.equal(scrollProgress(600, 2000, 800), 0.5);
  assert.equal(scrollProgress(1200, 2000, 800), 1);
  assert.equal(scrollProgress(1500, 2000, 800), 1);
  assert.equal(scrollProgress(-20, 2000, 800), 0);
  assert.equal(scrollProgress(100, 800, 800), 0);
  assert.equal(scrollProgress(100, 700, 800), 0);
  assert.equal(scrollProgress(NaN, 2000, 800), 0);
});

class FakeElement {
  constructor(tagName, attrs, children) {
    this.nodeType = 1;
    this.tagName = tagName;
    this.attrs = Object.assign({}, attrs || {});
    this.childNodes = children || [];
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
  }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  hasAttribute(name) { return Object.prototype.hasOwnProperty.call(this.attrs, name); }
  appendChild(child) { this.childNodes.push(child); return child; }
  set className(value) { this.attrs.class = value; }
}

function h(tag, attrs, ...children) {
  return new FakeElement(tag.toUpperCase(), attrs,
    children.map((c) => (typeof c === "string" ? { nodeType: 3, nodeValue: c } : c)));
}

function fakeDoc(body) {
  return {
    createDocumentFragment: () => new FakeElement("#fragment"),
    createElement: (tag) => new FakeElement(tag.toUpperCase()),
    createTextNode: (text) => ({ nodeType: 3, nodeValue: text }),
    defaultView: { DOMParser: class { parseFromString() { return { body: body }; } } },
  };
}

function serialize(node) {
  if (node.nodeType === 3) return node.nodeValue;
  const inner = node.childNodes.map(serialize).join("");
  if (node.tagName === "#fragment") return inner;
  const attrs = Object.keys(node.attrs).sort().map((k) => ` ${k}="${node.attrs[k]}"`).join("");
  return `<${node.tagName.toLowerCase()}${attrs}>${inner}</${node.tagName.toLowerCase()}>`;
}

test("article rebuild keeps allowlisted nodes only", () => {
  const body = h("body", {},
    h("p", { class: "lead", onclick: "steal()", style: "color:red" }, "Hello ",
      h("a", { href: "https://example.com/a", onmouseover: "x()", title: "More" }, "link"), "."),
    h("script", {}, "alert(1)"),
    h("style", {}, "p{}"),
    h("iframe", { src: "https://evil.example/" }),
    h("svg", {}, h("a", { href: "https://evil.example/" }, "inside svg")),
    h("section", {}, h("span", {}, "Unwrapped "), h("em", {}, "text")),
    h("p", {}, h("a", { href: "javascript:alert(1)" }, "Click here"), " and ",
      h("a", { href: "/relative" }, "relative")),
    h("img", { src: "https://cdn.example.com/a.png", alt: "A", width: "600", height: "100%", srcset: "x 2x" }),
    h("img", { src: "data:image/png;base64,AAAA", alt: "data" }),
    h("table", {}, h("tr", {}, h("td", { colspan: "2", style: "x" }, "Cell"))),
    h("ol", { start: "3", reversed: "", type: "a" }, h("li", {}, "Three")),
  );
  const html = serialize(rebuildArticle("ignored", fakeDoc(body)));
  assert.equal(html, [
    '<p>Hello <a href="https://example.com/a" rel="noopener noreferrer" target="_blank" title="More">link</a>.</p>',
    "Unwrapped <em>text</em>",
    "<p>Click here and relative</p>",
    '<img alt="A" decoding="async" loading="lazy" referrerpolicy="no-referrer" src="https://cdn.example.com/a.png" width="600"></img>',
    '<div class="rd-table"><table><tr><td colspan="2">Cell</td></tr></table></div>',
    '<ol reversed="" start="3"><li>Three</li></ol>',
  ].join(""));
});
