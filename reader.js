/* Kerning reader: text settings, story order, view choice, TL;DR text, bar visibility, and article nodes.
 *
 * Helpers for the in-site reader in index.html. Nothing here reads globals;
 * rebuildArticle builds into the document it is given.
 */
(function (root) {
  "use strict";

  const SIZES = ["1rem", "1.125rem", "1.25rem", "1.375rem"];
  // Column width in multiples of the text size, so lines keep their length as text grows.
  const WIDTHS = { narrow: 30, medium: 35, wide: 41 };
  const FONTS = ["sans", "serif"];
  const THEMES = ["auto", "light", "dark"];
  const DEFAULT_PREFS = { size: 1, width: "medium", font: "sans", theme: "auto" };

  function normalizePrefs(raw) {
    let p = raw;
    if (typeof p === "string") {
      try { p = JSON.parse(p); } catch (e) { p = null; }
    }
    if (!p || typeof p !== "object" || Array.isArray(p)) p = {};
    return {
      size: Number.isInteger(p.size) && p.size >= 0 && p.size < SIZES.length ? p.size : DEFAULT_PREFS.size,
      width: Object.prototype.hasOwnProperty.call(WIDTHS, p.width) ? p.width : DEFAULT_PREFS.width,
      font: FONTS.includes(p.font) ? p.font : DEFAULT_PREFS.font,
      theme: THEMES.includes(p.theme) ? p.theme : DEFAULT_PREFS.theme,
    };
  }

  /** Index of the first story after `from` that isRated(id) says is unrated, or -1. */
  function nextUnrated(ids, from, isRated) {
    const start = Number.isInteger(from) && from >= -1 ? from + 1 : 0;
    for (let i = start; i < ids.length; i++) {
      if (!isRated(ids[i])) return i;
    }
    return -1;
  }

  /** "reader", "frame", or "link" for an /api/read answer (null when it failed). */
  function chooseView(resp, preferOriginal) {
    if (!resp || typeof resp !== "object") return "link";
    const article = resp.view === "reader" && resp.article && typeof resp.article.html === "string";
    if (article && !preferOriginal) return "reader";
    if (resp.frame === true) return "frame";
    return article ? "reader" : "link";
  }

  const TLDR_MAX = 1200;

  /** An article's TL;DR as one trimmed line, or "" when it has none. */
  function tldrText(article) {
    const raw = article && typeof article === "object" ? article.tldr : "";
    if (typeof raw !== "string") return "";
    const text = raw.replace(/\s+/g, " ").trim();
    return text.length > TLDR_MAX ? text.slice(0, TLDR_MAX - 1).trimEnd() + "\u2026" : text;
  }

  /** The page's query string with ?read= set to id, or removed when id is empty. */
  function withRead(search, id) {
    const params = new URLSearchParams(search || "");
    if (id) params.set("read", id);
    else params.delete("read");
    const s = params.toString();
    return s ? "?" + s : "";
  }

  const BARS_HIDE_PX = 12;
  // About two lines of text, so going back over a sentence leaves the bars away.
  const BARS_SHOW_PX = 60;

  /**
   * The reader bars after the article scrolls to y. state is { hidden, lastY, travel }, where
   * travel is the distance moved since the scroll last changed direction. edges.top is how far
   * the top bar reaches into the article, and edges.end says the article's end is in view.
   */
  function barsAfterScroll(state, y, edges) {
    const was = state.travel || 0;
    const step = y - state.lastY;
    let travel = was;
    if (step > 0) travel = was > 0 ? was + step : step;
    else if (step < 0) travel = was < 0 ? was + step : step;
    let hidden = !!state.hidden;
    if (y <= edges.top || edges.end) hidden = false;
    else if (travel >= BARS_HIDE_PX) hidden = true;
    else if (travel <= -BARS_SHOW_PX) hidden = false;
    return { hidden: hidden, lastY: y, travel: travel };
  }

  /**
   * True when the reader has article content that actually overflows the scroller.
   * Minutes alone are not enough — a short viewport may need a bar; a tall one may not.
   */
  function progressEligible(article, scrollHeight, clientHeight) {
    if (!article || typeof article !== "object") return false;
    const height = Number(scrollHeight);
    const view = Number(clientHeight);
    if (!Number.isFinite(height) || !Number.isFinite(view)) return false;
    return height > view + 1;
  }

  /** Fraction of the article scrolled, 0–1. Zero when the page does not scroll. */
  function scrollProgress(scrollTop, scrollHeight, clientHeight) {
    const top = Number(scrollTop);
    const height = Number(scrollHeight);
    const view = Number(clientHeight);
    if (!Number.isFinite(top) || !Number.isFinite(height) || !Number.isFinite(view)) return 0;
    const range = height - view;
    if (range <= 0) return 0;
    if (top <= 0) return 0;
    if (top >= range) return 1;
    return top / range;
  }

  const ALLOWED = {
    P: [], BR: [], HR: [], H2: [], H3: [], H4: [], H5: [], H6: [],
    A: ["href", "title"], IMG: ["src", "alt", "title", "width", "height"],
    FIGURE: [], FIGCAPTION: [], BLOCKQUOTE: [], Q: [], CITE: [],
    UL: [], OL: ["start", "reversed"], LI: [], DL: [], DT: [], DD: [],
    PRE: [], CODE: [], KBD: [], SAMP: [], VAR: [],
    EM: [], STRONG: [], I: [], B: [], U: [], S: [], DEL: [], INS: [], MARK: [],
    SMALL: [], SUB: [], SUP: [], ABBR: ["title"], TIME: ["datetime"],
    TABLE: [], CAPTION: [], THEAD: [], TBODY: [], TFOOT: [], TR: [],
    TH: ["colspan", "rowspan", "scope"], TD: ["colspan", "rowspan"],
  };
  // Dropped with everything inside; other unknown tags keep their text.
  const DROP = new Set([
    "SCRIPT", "STYLE", "TEMPLATE", "NOSCRIPT", "IFRAME", "FRAME", "FRAMESET", "OBJECT", "EMBED",
    "SVG", "MATH", "CANVAS", "AUDIO", "VIDEO", "FORM", "INPUT", "BUTTON", "SELECT", "TEXTAREA",
    "LINK", "META", "BASE", "TITLE", "HEAD",
  ]);
  const NUMERIC = new Set(["width", "height", "colspan", "rowspan", "start"]);

  function webUrl(value) {
    try {
      const u = new URL(String(value).trim());
      return u.protocol === "https:" || u.protocol === "http:" ? u.href : "";
    } catch (e) {
      return "";
    }
  }

  /** Article HTML as fresh nodes in `doc`, keeping only allowlisted tags and attributes. */
  function rebuildArticle(html, doc) {
    const Parser = (doc.defaultView && doc.defaultView.DOMParser) || root.DOMParser;
    const parsed = new Parser().parseFromString(String(html || ""), "text/html");
    const out = doc.createDocumentFragment();

    function copyChildren(from, into) {
      for (const node of Array.from(from.childNodes)) {
        if (node.nodeType === 3) {
          into.appendChild(doc.createTextNode(node.nodeValue));
        } else if (node.nodeType === 1) {
          copyElement(node, into);
        }
      }
    }

    function copyElement(node, into) {
      const tag = String(node.tagName).toUpperCase();
      if (DROP.has(tag)) return;
      const names = ALLOWED[tag];
      if (!names) {
        copyChildren(node, into);
        return;
      }
      const el = doc.createElement(tag.toLowerCase());
      for (const name of names) {
        const value = node.getAttribute(name);
        if (value === null) continue;
        if (name === "href" || name === "src") {
          const url = webUrl(value);
          if (url) el.setAttribute(name, url);
        } else if (NUMERIC.has(name)) {
          if (/^\d{1,5}$/.test(value)) el.setAttribute(name, value);
        } else {
          el.setAttribute(name, value);
        }
      }
      if (tag === "A") {
        if (!el.hasAttribute("href")) {
          copyChildren(node, into);
          return;
        }
        el.setAttribute("target", "_blank");
        el.setAttribute("rel", "noopener noreferrer");
      } else if (tag === "IMG") {
        if (!el.hasAttribute("src")) return;
        el.setAttribute("loading", "lazy");
        el.setAttribute("decoding", "async");
        el.setAttribute("referrerpolicy", "no-referrer");
      }
      if (tag === "TABLE") {
        const wrap = doc.createElement("div");
        wrap.className = "rd-table";
        wrap.appendChild(el);
        into.appendChild(wrap);
      } else {
        into.appendChild(el);
      }
      copyChildren(node, el);
    }

    copyChildren(parsed.body, out);
    return out;
  }

  const api = {
    SIZES: SIZES,
    WIDTHS: WIDTHS,
    FONTS: FONTS,
    THEMES: THEMES,
    DEFAULT_PREFS: DEFAULT_PREFS,
    normalizePrefs: normalizePrefs,
    nextUnrated: nextUnrated,
    chooseView: chooseView,
    TLDR_MAX: TLDR_MAX,
    tldrText: tldrText,
    withRead: withRead,
    BARS_HIDE_PX: BARS_HIDE_PX,
    BARS_SHOW_PX: BARS_SHOW_PX,
    barsAfterScroll: barsAfterScroll,
    progressEligible: progressEligible,
    scrollProgress: scrollProgress,
    rebuildArticle: rebuildArticle,
  };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.KerningReader = api;
})(typeof window !== "undefined" ? window : globalThis);
