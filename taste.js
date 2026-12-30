/* Kerning taste: tokens, learned weights, and the personal rerank.
 *
 * Shared by index.html and scripts/weekly_email.mjs so the site and the
 * weekly email order an edition the same way. Every function takes the
 * profile explicitly; nothing here reads globals.
 */
(function (root) {
  "use strict";

  const LEXICON = [
    ["typography",3,"typographic"],["typeface",3],["typesetting",3],["kerning",3],
    ["baseline grid",3],["font",3,"fonts"],["variable font",3],["lettering",3],
    ["figma",3],["design system",3,"design systems"],["design token",3,"design tokens"],
    ["ux",3,"user experience"],["ui",3,"user interface"],["usability",3],
    ["interaction design",3],["visual design",3],["graphic design",3],
    ["product design",3],["industrial design",3],["information architecture",3],
    ["wireframe",3],["human interface",3],["material design",3],["skeuomorph",3],
    ["bauhaus",3],["swiss design",3],["illustration",3],["iconography",3],
    ["accessibility",3,"a11y"],["wcag",3],["screen reader",3],["motion design",3],
    ["brand identity",3],["color palette",3],["grid system",3],["web design",3],
    ["logo",3],["legibility",3],["type design",3],
    ["icons",2],["illustrator",2],["branding",2],["palette",2],["colour",2],
    ["layout",2],["css",2],["tailwind",2],["svg",2],["animation",2],["prototype",2,"prototyping"],
    ["poster",2],["dark mode",2],["aesthetic",2,"aesthetics"],
    ["designer",2],["redesign",2],["readability",2],
    ["product strategy",2],["product sense",2],["roadmap",2],
    ["prioritization",2],["prd",2],["user research",2],
    ["outcome-based",2],["product-led",2],
    ["product management",3],["product manager",3],
    ["product discovery",3],["product role",3],["product model",3],
    ["product owner",2,"product owners"],
    ["jobs to be done",3,"jtbd"],
    ["opportunity solution tree",3],["dual-track",3],
    ["continuous discovery",3],["product ops",3],
    ["design",1],["craft",1],["interface",1],
  ];

  const MAX_PER_DOMAIN = 2;
  const MAX_PER_SOURCE = 4;
  // Same list as _STORY_STOP in kerning_fetch.py.
  const STORY_STOP = new Set([
    "how", "the", "and", "with", "from", "for", "that", "this", "are", "was",
    "use", "using", "who", "what", "when", "your", "into", "its", "but", "not",
    "you", "can", "has", "have", "had", "his", "her", "our", "their", "than",
    "then", "them", "also", "just", "about", "over", "after", "more", "most",
    "some", "any", "all", "via", "new", "why", "where", "which", "while",
    "will", "been", "they", "one", "get",
  ]);
  const TASTE_WEIGHT = 2.0;
  const DOWNVOTE_PENALTY = 8;
  const MATCHES_PROFILE = "matches your profile";

  const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));

  function domainOf(url) {
    if (!url) return "";
    try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return ""; }
  }

  function normalizeArticleUrl(raw) {
    const s = String(raw || "").trim();
    if (!s) return "";
    try {
      const u = new URL(/^https?:\/\//i.test(s) ? s : "https://" + s);
      u.hash = "";
      return u.toString();
    } catch (e) {
      return "";
    }
  }

  // For typed input only. normalizeArticleUrl stays lenient because it also
  // builds canonical keys for stored items.
  function looksLikeWebUrl(raw) {
    const s = String(raw || "").trim();
    if (!s || /\s/.test(s)) return false;
    if (/^[a-z][a-z0-9+.-]*:/i.test(s) && !/^https?:\/\//i.test(s)) return false;
    const url = normalizeArticleUrl(s);
    if (!url) return false;
    const host = new URL(url).hostname;
    return /^([a-z0-9-]+\.)+([a-z]{2,}|xn--[a-z0-9-]+)$/i.test(host);
  }

  function canonUrl(url) {
    return normalizeArticleUrl(url).replace(/\/+$/, "").toLowerCase();
  }

  function lexiconFormHits(hay, form) {
    return form.indexOf(" ") >= 0
      ? hay.indexOf(form) >= 0
      : new RegExp("\\b" + form.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b").test(hay);
  }

  function lexiconEntryHits(hay, entry) {
    if (lexiconFormHits(hay, entry[0])) return true;
    for (let i = 2; i < entry.length; i++) {
      if (lexiconFormHits(hay, entry[i])) return true;
    }
    return false;
  }

  function asList(value) {
    return Array.isArray(value) ? value : [];
  }

  function asMap(value) {
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  }

  function tokensOf(item) {
    const hay = ((item.title || "") + " " + domainOf(item.url)).toLowerCase();
    const set = new Set();
    for (let i = 0; i < LEXICON.length; i++) {
      const entry = LEXICON[i];
      if (entry[1] < 2) continue;
      if (lexiconEntryHits(hay, entry)) set.add(entry[0]);
    }
    const d = domainOf(item.url);
    if (d) set.add("site:" + d);
    asList(item.authors).forEach((a) => {
      if (a) set.add("person:" + String(a).toLowerCase());
    });
    return Array.from(set);
  }

  function isPackPerson(p) {
    if (!p) return false;
    if (p.pack === "x-following") return true;
    return p.addedAt === 0 && p.network === "x";
  }

  // Rating records carry their own title, url, and authors; `items` only
  // fills gaps for older records that lack them.
  function buildWeights(profile, items) {
    profile = asMap(profile);
    const byId = {};
    asList(items).forEach((it) => { if (it && !byId[it.id]) byId[it.id] = it; });
    const seeds = asMap(profile.seeds);
    const weights = {};
    function bump(tokens, delta) {
      tokens.forEach((t) => {
        weights[t] = clamp((weights[t] || 0) + delta, -6, 6);
      });
    }
    const articleCanons = {};
    asList(seeds.articles).forEach((a) => {
      if (!a || !a.url) return;
      const c = canonUrl(a.url);
      if (c) articleCanons[c] = true;
      bump(tokensOf({ title: a.title || "", url: a.url }), 1);
    });
    asList(seeds.people).forEach((p) => {
      if (!p || !p.handle) return;
      bump(["person:" + String(p.handle).toLowerCase()], 2);
      const seen = new Set();
      asList(p.links).forEach((lnk) => {
        tokensOf({ title: (lnk && lnk.title) || "", url: (lnk && lnk.url) || "" })
          .forEach((t) => { if (t.indexOf("person:") !== 0) seen.add(t); });
      });
      bump(Array.from(seen), 1);
    });
    const ratings = asMap(profile.ratings);
    Object.keys(ratings).forEach((id) => {
      const rec = ratings[id];
      if (!rec || !rec.r) return;
      const src = byId[id] || {};
      const item = {
        id: id,
        title: src.title || rec.title || "",
        url: src.url || rec.url || "",
        authors: asList(src.authors).length ? src.authors : asList(rec.authors),
      };
      let toks = tokensOf(item);
      if (rec.r < 0) toks = toks.filter((t) => t.indexOf("site:") !== 0);
      // A liked story that also sits in Articles you like is one signal.
      else if (articleCanons[canonUrl(item.url)]) return;
      bump(toks, rec.r);
    });
    return weights;
  }

  // Only the reader's own signals count; the default people pack seeds
  // weights for everyone and must not reorder the published picks.
  function hasLearnedTaste(profile, weights) {
    profile = asMap(profile);
    const seeds = asMap(profile.seeds);
    const own = Object.keys(asMap(profile.ratings)).length > 0
      || asList(seeds.articles).length > 0
      || asList(seeds.people).some((p) => !isPackPerson(p));
    return own && Object.keys(weights || {}).some((k) => weights[k]);
  }

  function learnedScore(weights, item) {
    const toks = tokensOf(item);
    let sum = 0;
    toks.forEach((t) => { sum += weights[t] || 0; });
    return sum / Math.sqrt(Math.max(toks.length, 1));
  }

  function downvotedCanons(profile) {
    const set = {};
    const ratings = asMap(asMap(profile).ratings);
    Object.keys(ratings).forEach((id) => {
      const rec = ratings[id];
      if (!rec || !(rec.r < 0)) return;
      const c = canonUrl(rec.url);
      if (c) set[c] = true;
    });
    return set;
  }

  function isDownvoted(profile, item, canons) {
    if (!item) return false;
    const rec = asMap(asMap(profile).ratings)[item.id];
    if (rec && rec.r < 0) return true;
    const c = canonUrl(item.url);
    return !!(c && (canons || downvotedCanons(profile))[c]);
  }

  function storyWords(title) {
    return String(title || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim().split(/\s+/).filter(Boolean);
  }

  function isContentWord(word) {
    return word.length >= 3 && !STORY_STOP.has(word);
  }

  function contentCount(title) {
    return storyWords(title).filter(isContentWord).length;
  }

  /** Same site and a shared four-word run that still holds three real words. */
  function sameStory(a, b) {
    const da = domainOf(a && a.url);
    const db = domainOf(b && b.url);
    if (!da || da !== db) return false;
    const wa = storyWords(a && a.title);
    const phrases = new Set();
    for (let i = 0; i <= wa.length - 4; i++) {
      const run = wa.slice(i, i + 4);
      if (run.filter(isContentWord).length >= 3) phrases.add(run.join(" "));
    }
    if (!phrases.size) return false;
    const wb = storyWords(b && b.title);
    for (let i = 0; i <= wb.length - 4; i++) {
      const run = wb.slice(i, i + 4);
      if (run.filter(isContentWord).length >= 3 && phrases.has(run.join(" "))) return true;
    }
    return false;
  }

  function asNumber(value) {
    return typeof value === "number" ? value : 0;
  }

  /** One post per story. The fuller title stays and keeps the pair's higher score. */
  function collapseStories(items) {
    const kept = [];
    (items || []).forEach((it) => {
      const idx = kept.findIndex((k) => sameStory(k, it));
      if (idx < 0) { kept.push(it); return; }
      const twin = kept[idx];
      const fuller = contentCount(it.title) > contentCount(twin.title)
        || (contentCount(it.title) === contentCount(twin.title) && asNumber(it.score) > asNumber(twin.score));
      const winner = Object.assign({}, fuller ? it : twin);
      winner.score = Math.max(asNumber(twin.score), asNumber(it.score));
      if ("total" in twin || "total" in it) {
        winner.total = Math.max(asNumber(twin.total), asNumber(it.total));
      }
      kept[idx] = winner;
    });
    return kept;
  }

  // Same caps as diversify() in kerning_fetch.py. Pinned items keep their slots.
  function diversifyItems(items, limit, pinned) {
    const collapsed = collapseStories(items);
    const pinnedIds = {};
    (pinned || []).forEach((it) => { if (it && it.id) pinnedIds[it.id] = true; });
    pinned = collapsed.filter((it) => pinnedIds[it.id]);
    items = collapsed;
    const perDomain = {};
    const perSource = {};
    const out = [];
    const taken = new Set();
    function take(it) {
      const d = domainOf(it.url);
      const s = (it.sources || [])[0] || "";
      perDomain[d] = (perDomain[d] || 0) + 1;
      perSource[s] = (perSource[s] || 0) + 1;
      taken.add(it.id);
      out.push(it);
    }
    (pinned || []).forEach(take);
    for (const it of items) {
      if (out.length >= limit) break;
      if (taken.has(it.id)) continue;
      const d = domainOf(it.url);
      const s = (it.sources || [])[0] || "";
      if ((perDomain[d] || 0) >= MAX_PER_DOMAIN || (perSource[s] || 0) >= MAX_PER_SOURCE) continue;
      take(it);
    }
    return out;
  }

  // Rerank an edition's candidates by the profile's taste. Without learned
  // weights the published picks come back as they are.
  function personalize(profile, weights, candidates, picks, pinnedIds) {
    if (!hasLearnedTaste(profile, weights)) return picks.slice();
    const limit = picks.length;
    const canons = downvotedCanons(profile);
    const scored = candidates.map((it) => {
      const learned = learnedScore(weights, it);
      const total = (it.score || 0) + TASTE_WEIGHT * learned
        - (isDownvoted(profile, it, canons) ? DOWNVOTE_PENALTY : 0);
      let reasons = it.reasons || [];
      if (learned >= 0.6 && !reasons.some((r) => r[0] === MATCHES_PROFILE)) {
        reasons = reasons.concat([[MATCHES_PROFILE, 1]]);
      }
      return Object.assign({}, it, { total: total, reasons: reasons });
    }).sort((a, b) => b.total - a.total);
    const pinned = pinnedIds ? scored.filter((it) => pinnedIds[it.id]) : [];
    return diversifyItems(scored, limit, pinned).sort((a, b) => b.total - a.total);
  }

  const api = {
    LEXICON: LEXICON,
    MATCHES_PROFILE: MATCHES_PROFILE,
    clamp: clamp,
    domainOf: domainOf,
    normalizeArticleUrl: normalizeArticleUrl,
    looksLikeWebUrl: looksLikeWebUrl,
    canonUrl: canonUrl,
    lexiconFormHits: lexiconFormHits,
    lexiconEntryHits: lexiconEntryHits,
    tokensOf: tokensOf,
    isPackPerson: isPackPerson,
    buildWeights: buildWeights,
    hasLearnedTaste: hasLearnedTaste,
    learnedScore: learnedScore,
    diversifyItems: diversifyItems,
    personalize: personalize,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.KerningTaste = api;
})(typeof window !== "undefined" ? window : globalThis);
