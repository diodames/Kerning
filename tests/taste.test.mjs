import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { buildWeights, personalize, tokensOf, hasLearnedTaste, looksLikeWebUrl } = require("../taste.js");

function profile(extra) {
  return Object.assign({
    ratings: {}, saved: [], seeds: { people: [], resources: [], articles: [] }, deleted: {},
  }, extra || {});
}

function item(id, title, url, extra) {
  return Object.assign({ id: id, title: title, url: url, score: 5, sources: ["hn"], reasons: [] }, extra || {});
}

test("tokens include lexicon terms, site, and authors", () => {
  const toks = tokensOf({ title: "Variable font tricks", url: "https://www.example.com/a", authors: ["Ann"] });
  assert.ok(toks.includes("font"));
  assert.ok(toks.includes("variable font"));
  assert.ok(toks.includes("site:example.com"));
  assert.ok(toks.includes("person:ann"));
});

test("typed URLs need a real-looking host", () => {
  for (const ok of ["example.com", "https://www.example.com/a?b=1", "http://sub.example.co.uk/x",
    "blog.example.dev/post#top", "xn--bcher-kva.example"]) {
    assert.equal(looksLikeWebUrl(ok), true, ok);
  }
  for (const bad of ["", "nope", "foo bar.com", "https://localhost", "example.", "ftp://example.com",
    "mailto:a@example.com", "javascript:alert(1)", "example.c0m"]) {
    assert.equal(looksLikeWebUrl(bad), false, bad);
  }
});

test("ratings move weights; downvotes skip the site token", () => {
  const p = profile({ ratings: {
    a: { r: 1, title: "Typography basics", url: "https://type.example/a" },
    b: { r: -1, title: "Figma plugin", url: "https://plug.example/b" },
  } });
  const w = buildWeights(p, []);
  assert.equal(w.typography, 1);
  assert.equal(w["site:type.example"], 1);
  assert.equal(w.figma, -1);
  assert.equal(w["site:plug.example"], undefined);
});

test("a liked story listed under articles counts once", () => {
  const url = "https://type.example/a";
  const p = profile({
    ratings: { a: { r: 1, title: "Typography basics", url: url } },
    seeds: { people: [], resources: [], articles: [{ id: "art:" + url, url: url, title: "Typography basics" }] },
  });
  const both = buildWeights(p, []);
  const ratedOnly = buildWeights(profile({
    ratings: { a: { r: 1, title: "Typography basics", url: url } },
  }), []);
  assert.equal(both.typography, ratedOnly.typography);
  assert.equal(both["site:type.example"], 1);
});

test("malformed profile fields do not crash weighting", () => {
  const items = [item("1", "Typography", "https://type.example/a")];
  assert.doesNotThrow(() => buildWeights({ seeds: { people: "x" } }, items));
  assert.doesNotThrow(() => buildWeights({
    ratings: "nope",
    seeds: { articles: "y", people: [{ handle: "ann", links: "z" }] },
  }, items));
  assert.doesNotThrow(() => personalize({ seeds: { people: "x" } }, {}, items, items));
  const w = buildWeights({
    ratings: { a: { r: 1, title: "Typography basics", url: "https://type.example/a", authors: "Ann" } },
  }, []);
  assert.equal(w.typography, 1);
});

test("without learned taste the published picks come back unchanged", () => {
  const picks = [item("1", "One", "https://a.example/1"), item("2", "Two", "https://b.example/2")];
  const cands = picks.concat([item("3", "Typography", "https://c.example/3", { score: 50 })]);
  const p = profile({ seeds: { people: [{ network: "x", handle: "pack", addedAt: 0, pack: "x-following" }],
    resources: [], articles: [] } });
  const w = buildWeights(p, []);
  assert.equal(hasLearnedTaste(p, w), false);
  assert.deepEqual(personalize(p, w, cands, picks).map((i) => i.id), ["1", "2"]);
});

test("taste promotes matching candidates and penalises downvotes", () => {
  const picks = [item("1", "Generic news", "https://a.example/1", { score: 6 }),
    item("2", "Other news", "https://b.example/2", { score: 5.5 })];
  const cands = picks.concat([item("3", "Typography and kerning", "https://c.example/3", { score: 4 })]);
  const p = profile({ ratings: {
    x: { r: 1, title: "Typography and kerning notes", url: "https://c.example/old" },
    "1": { r: -1, title: "Generic news", url: "https://a.example/1" },
  } });
  const w = buildWeights(p, []);
  const out = personalize(p, w, cands, picks);
  assert.deepEqual(out.map((i) => i.id), ["3", "2"]);
  assert.ok(out[0].reasons.some((r) => r[0] === "matches your profile"));
});

test("diversity caps two per domain; pinned items keep their slot", () => {
  const p = profile({ ratings: { x: { r: 1, title: "Typography", url: "https://same.example/x" } } });
  const w = buildWeights(p, []);
  const cands = [1, 2, 3, 4].map((n) => item("s" + n, "Typography " + n, "https://same.example/" + n, { score: 10 - n }))
    .concat([item("o", "Other", "https://other.example/o", { score: 1 })]);
  const picks = cands.slice(0, 3);
  assert.deepEqual(personalize(p, w, cands, picks).map((i) => i.id), ["s1", "s2", "o"]);
  const pinned = personalize(p, w, cands, picks, { s4: true }).map((i) => i.id);
  assert.ok(pinned.includes("s4"));
  assert.equal(pinned.length, 3);
});

const ROUNDUP = "🎙️ How I AI: How two basketball coaches use AI to decide who plays and how to practice";
const EPISODE = "How two basketball coaches built an AI assistant coach with Claude Code | Bill Dettering and Mike Murphy (Hoopsalytics)";
const LENNY = "https://www.lennysnewsletter.com/p/";

function learned() {
  const p = profile({ ratings: { z: { r: 1, title: "Quilting patterns", url: "https://quilt.example/a" } } });
  return { p: p, w: buildWeights(p, []) };
}

test("a roundup and its episode become the fuller post", () => {
  const { p, w } = learned();
  const roundup = item("r", ROUNDUP, LENNY + "how-i-ai", { score: 2.589 });
  const episode = item("e", EPISODE, LENNY + "episode", { score: 2.51 });
  const other = item("o", "Community wisdom: missing the joy of building", LENNY + "wisdom", { score: 2.2 });
  const far = item("f", "Notes from a workshop", "https://other.example/f", { score: 1 });
  const picks = [roundup, episode, other, far];
  const out = personalize(p, w, picks, picks);
  assert.ok(out.some((i) => i.id === "e"));
  assert.ok(!out.some((i) => i.id === "r"));
  assert.ok(out.some((i) => i.id === "o"));
  const kept = out.find((i) => i.id === "e");
  assert.equal(kept.score, 2.589);
  assert.equal(kept.url, episode.url);
  assert.ok(kept.total >= other.score);
});

test("the same phrase on another site, and a generic phrase, both stay", () => {
  const { p, w } = learned();
  const episode = item("e", EPISODE, LENNY + "episode", { score: 2 });
  const thread = item("h", EPISODE, "https://news.ycombinator.com/item?id=1", { score: 3 });
  const button = item("b", "How to design a button", "https://example.com/button", { score: 4 });
  const system = item("s", "How to design a system", "https://example.com/system", { score: 3.5 });
  const picks = [button, system, thread, episode];
  const out = personalize(p, w, picks, picks);
  assert.deepEqual(out.map((i) => i.id).sort(), ["b", "e", "h", "s"]);
});
