"""Reader view for GET /api/read: fetch a digest story and decide how to show it.

A story shows in Kerning's own type when the article is free, not opted out,
and long enough to be an article. Otherwise the original is framed where the
site allows it, or the reader links out.
"""

import ipaddress
import json
import os
import re
import socket
import sys
import time
import unicodedata
from collections import namedtuple
from urllib.parse import urljoin, urlparse

import nh3
import requests
import trafilatura
from lxml import etree
from lxml import html as lxml_html
from trafilatura.utils import decode_file

from kerning_lib import tldr

_HERE = os.path.dirname(os.path.abspath(__file__))
_QUALITY_PATH = os.path.join(_HERE, "quality.json")

UA = "Mozilla/5.0 (compatible; KerningReader/1.0; +https://www.kerningdigest.com)"
TIMEOUT = 8
DEADLINE = 10
MAX_BYTES = 3 * 1024 * 1024
MAX_REDIRECTS = 5
MIN_WORDS = 150
WORDS_PER_MINUTE = 230
ORIGINS = ("https://www.kerningdigest.com", "https://kerningdigest.com")
ID_RE = re.compile(r"^[0-9a-f]{12}$")

READER = "reader"
FRAME = "frame"
LINK = "link"

ALLOWED_TAGS = {
    "p", "br", "hr", "h2", "h3", "h4", "h5", "h6", "a", "img", "figure",
    "figcaption", "blockquote", "q", "cite", "ul", "ol", "li", "dl", "dt", "dd",
    "pre", "code", "kbd", "samp", "var", "em", "strong", "i", "b", "u", "s",
    "del", "ins", "mark", "small", "sub", "sup", "abbr", "time", "table",
    "caption", "thead", "tbody", "tfoot", "tr", "th", "td",
}
ALLOWED_ATTRIBUTES = {
    "a": {"href", "title"},
    "img": {"src", "alt", "title", "width", "height"},
    "abbr": {"title"},
    "time": {"datetime"},
    "ol": {"start", "reversed"},
    "th": {"colspan", "rowspan", "scope"},
    "td": {"colspan", "rowspan"},
}
FORCED_ATTRIBUTES = {
    "a": {"target": "_blank"},
    "img": {"loading": "lazy", "decoding": "async", "referrerpolicy": "no-referrer"},
}
WEB_SCHEMES = {"http", "https"}
EMBEDS = (
    ("youtube.com", "Watch the video on YouTube"),
    ("youtube-nocookie.com", "Watch the video on YouTube"),
    ("youtu.be", "Watch the video on YouTube"),
    ("vimeo.com", "Watch the video on Vimeo"),
    ("loom.com", "Watch the video on Loom"),
    ("codepen.io", "Open the CodePen demo"),
    ("figma.com", "Open the Figma file"),
)
OLDEST_DATE = "2005-01-01"

Page = namedtuple("Page", "url status headers body")


class FetchError(Exception):
    """`reason` is "blocked" for bot walls (401, 403, 429), else "fetch_failed"."""

    def __init__(self, reason, detail=""):
        super().__init__(detail or reason)
        self.reason = reason


def find_item(digest, item_id):
    """The story with this id in any edition's picks or candidates, or None."""
    if not isinstance(digest, dict) or not ID_RE.match(item_id or ""):
        return None
    lists = []
    for pack in (digest.get("cadences") or {}).values():
        if isinstance(pack, dict):
            lists.append(pack.get("items") or [])
            lists.append(pack.get("candidates") or [])
    lists.append(digest.get("items") or [])
    for items in lists:
        for it in items:
            if isinstance(it, dict) and it.get("id") == item_id and it.get("url"):
                return it
    return None


def reader_skip(path=None):
    try:
        with open(path or _QUALITY_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    domains = data.get("reader_skip") if isinstance(data, dict) else None
    return [str(d).strip().lower().lstrip(".") for d in domains or [] if d]


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------

def _public_host(host, port):
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError):
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        except ValueError:
            return False
        mapped = getattr(ip, "ipv4_mapped", None)
        if mapped is not None:
            ip = mapped
        if not ip.is_global:
            return False
    return True


def _read_capped(resp, deadline):
    length = resp.headers.get("Content-Length") or ""
    if length.isdigit() and int(length) > MAX_BYTES:
        raise FetchError("fetch_failed", "page too large")
    chunks = []
    total = 0
    for chunk in resp.iter_content(64 * 1024):
        total += len(chunk)
        if total > MAX_BYTES:
            raise FetchError("fetch_failed", "page too large")
        if time.monotonic() > deadline:
            raise FetchError("fetch_failed", "page too slow")
        chunks.append(chunk)
    return b"".join(chunks)


def safe_get(url, session=None):
    """GET a public http(s) page, checking every redirect hop by hand."""
    http = session or requests
    deadline = time.monotonic() + DEADLINE
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlparse(current)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise FetchError("fetch_failed", "not a web address")
        try:
            port = parts.port or (443 if parts.scheme == "https" else 80)
        except ValueError:
            raise FetchError("fetch_failed", "bad port")
        # Resolution is checked before connecting and requests resolves again,
        # so this keeps feed URLs from pointing inward but not DNS rebinding.
        if not _public_host(parts.hostname, port):
            raise FetchError("fetch_failed", "not a public address")
        try:
            resp = http.get(
                current,
                headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.5"},
                timeout=TIMEOUT,
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException as e:
            raise FetchError("fetch_failed", str(e))
        try:
            location = resp.headers.get("Location")
            if resp.status_code in (301, 302, 303, 307, 308) and location:
                current = urljoin(current, location)
                continue
            if resp.status_code in (401, 403, 429):
                raise FetchError("blocked", "HTTP %s" % resp.status_code)
            if not 200 <= resp.status_code < 300:
                raise FetchError("fetch_failed", "HTTP %s" % resp.status_code)
            return Page(current, resp.status_code, resp.headers, _read_capped(resp, deadline))
        except requests.RequestException as e:
            raise FetchError("fetch_failed", str(e))
        finally:
            resp.close()
    raise FetchError("fetch_failed", "too many redirects")


# --------------------------------------------------------------------------
# Signals: framing, paywalls, opt-outs
# --------------------------------------------------------------------------

def _header(headers, name):
    if not headers:
        return ""
    want = name.lower()
    for key, value in headers.items():
        if str(key).lower() == want:
            return str(value or "")
    return ""


def _source_matches(source, origin):
    scheme = ""
    rest = source
    if "://" in source:
        scheme, rest = source.split("://", 1)
        if scheme not in ("http", "https"):
            return False
    host = rest.split("/", 1)[0]
    if ":" in host:
        host, port = host.rsplit(":", 1)
        if port not in ("443", "*"):
            return False
    want = (urlparse(origin).hostname or "").lower()
    if not host or not want:
        return False
    if host.startswith("*."):
        return want.endswith(host[1:])
    return host == want


def _ancestors_allow(sources, origins):
    for src in sources:
        if src in ("*", "https:", "http:"):
            return True
        if any(_source_matches(src, origin) for origin in origins):
            return True
    return False


def frame_allowed(headers, origins=ORIGINS):
    """True when a browser on `origins` may frame a page with these headers."""
    policies = []
    for policy in _header(headers, "Content-Security-Policy").split(","):
        for directive in policy.split(";"):
            parts = directive.strip().lower().split()
            if parts and parts[0] == "frame-ancestors":
                policies.append(parts[1:])
    if policies:
        return all(_ancestors_allow(sources, origins) for sources in policies)
    for value in _header(headers, "X-Frame-Options").lower().split(","):
        words = value.strip().split()
        if words and words[0] in ("deny", "sameorigin", "allow-from"):
            return False
    return True


_AUDIENCE = re.compile(r'\\?"audience\\?"\s*:\s*\\?"(only_paid|founding)\\?"')
_PAYWALL_CLASS = re.compile(r'class="(?:[^"]*\s)?paywall(?:\s[^"]*)?"')
_LD_JSON = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I
)
_META = re.compile(r"<meta\b[^>]*>", re.I)
_ROBOTS_NAME = re.compile(r"""name\s*=\s*["']?robots["'\s/>]""", re.I)


def _ld_not_free(node):
    if isinstance(node, list):
        return any(_ld_not_free(n) for n in node)
    if not isinstance(node, dict):
        return False
    flag = node.get("isAccessibleForFree")
    if flag is False or (isinstance(flag, str) and flag.strip().lower() == "false"):
        return True
    return any(_ld_not_free(v) for v in node.values() if isinstance(v, (dict, list)))


def paywalled(html):
    """Substack paid audiences, a paywall block, or JSON-LD marked not free."""
    if not html:
        return False
    if _AUDIENCE.search(html) or _PAYWALL_CLASS.search(html):
        return True
    for block in _LD_JSON.findall(html):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        if _ld_not_free(data):
            return True
    return False


def _host(url):
    host = (urlparse(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _skipped(url, skip):
    host = _host(url)
    if not host:
        return False
    return any(host == d or host.endswith("." + d) for d in skip)


def opted_out(html, headers, url, skip=None):
    """Domain on reader_skip, or noarchive in X-Robots-Tag or the robots meta tag."""
    if _skipped(url, reader_skip() if skip is None else skip):
        return True
    if "noarchive" in _header(headers, "X-Robots-Tag").lower():
        return True
    for tag in _META.findall(html or ""):
        if _ROBOTS_NAME.search(tag) and "noarchive" in tag.lower():
            return True
    return False


# --------------------------------------------------------------------------
# Extraction
# --------------------------------------------------------------------------

def decode_html(body):
    return decode_file(body) if body else ""


_YOUTUBE_EMBED = re.compile(r"/embed/([A-Za-z0-9_-]{6,})")


def _embed_link(src, base_url):
    href = urljoin(base_url, (src or "").strip())
    if urlparse(href).scheme not in ("http", "https"):
        return None
    host = _host(href)
    for key, label in EMBEDS:
        if host == key or host.endswith("." + key):
            m = _YOUTUBE_EMBED.search(urlparse(href).path) if "youtube" in key else None
            if m:
                href = "https://www.youtube.com/watch?v=" + m.group(1)
            return href, label
    return None


_EMBED_TOKEN = re.compile(r"^kerningembed(\d+)$")
_EMBED_LEFTOVER = re.compile(r"\s*kerningembed\d+\s*")
_QUOTE_START = re.compile(r"kerningquote(\d+)")
_QUOTE_END = re.compile(r"kerningquoteend(\d+)")
_QUOTE_LEFTOVER = re.compile(r"kerningquote\d+\s*|\s*kerningquoteend\d+")
_QUOTE_BREAK = re.compile(r"\s*kerningbreak\s*")
# Invisible separator: not whitespace, so the extractor's trimming stops at it.
_GAP = "\u2063"
_INLINE = (
    "a", "b", "code", "del", "em", "i", "ins", "kbd", "s", "samp", "strong",
    "sub", "sup", "u", "var",
)
_PLAIN = (
    "abbr", "bdi", "bdo", "cite", "data", "dfn", "font", "label", "mark", "q",
    "small", "span", "time",
)
_ITEMS = ("li", "dd", "dt")
_BLOCKS = {
    "address", "article", "aside", "blockquote", "details", "div", "dl",
    "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
    "ol", "p", "pre", "section", "table", "ul",
}
_QUOTE_LINES = {"div", "footer", "header", "p"}


def _flatten_item(item):
    """A list item's paragraphs as line breaks, since trafilatura 2.0 splits
    an item at its first paragraph."""
    etree.strip_tags(item, *_PLAIN)
    for i, p in enumerate([p for p in item if p.tag == "p"]):
        if i:
            p.addprevious(lxml_html.Element("br"))
        p.drop_tag()


def _flatten_inline(tree):
    """One level of inline tags outside <pre>.

    trafilatura 2.0 splits a paragraph at a tag nested in another and
    reorders them in list items. A link keeps its text and loses the
    formatting inside or around it.
    """
    for el in list(tree.iter(*_INLINE)):
        if el.getparent() is None or not any(c.tag in _INLINE or c.tag == "br" for c in el):
            continue
        if any(a.tag == "pre" for a in el.iterancestors()):
            continue
        if el.tag == "a":
            etree.strip_tags(el, *_INLINE)
        else:
            el.drop_tag()


def _pin_spaces(el):
    """Put _GAP beside the spaces at an inline element's edges, which the
    extractor otherwise trims in list items."""
    prev = el.getprevious()
    parent = el.getparent()
    if prev is not None:
        if prev.tail and prev.tail[-1].isspace():
            prev.tail += _GAP
    elif parent is not None and parent.text and parent.text[-1].isspace():
        parent.text += _GAP
    if el.text and el.text[0].isspace():
        el.text = _GAP + el.text
    last = el[-1] if len(el) else None
    if last is not None:
        if last.tail and last.tail[-1].isspace():
            last.tail += _GAP
    elif el.text and el.text[-1].isspace():
        el.text += _GAP
    if el.tail and el.tail[0].isspace():
        el.tail = _GAP + el.tail


def _wrap_loose(box):
    """Put a box's loose text and inline tags in paragraphs; the extractor
    drops text that sits straight in a div."""
    para = None
    if box.text and box.text.strip():
        para = lxml_html.Element("p")
        para.text, box.text = box.text, None
        box.insert(0, para)
    for child in list(box):
        if child is para:
            continue
        if not isinstance(child.tag, str) or child.tag in _BLOCKS:
            para = None
            if child.tail and child.tail.strip():
                para = lxml_html.Element("p")
                para.text, child.tail = child.tail, None
                child.addnext(para)
            continue
        if para is None:
            para = lxml_html.Element("p")
            child.addprevious(para)
        para.append(child)


def _append_text(el, text):
    if not text:
        return
    if len(el):
        el[-1].tail = (el[-1].tail or "") + text
    else:
        el.text = (el.text or "") + text


def _mark_quote(quote, n):
    """A quote of plain paragraphs as one paragraph between tokens.

    The extractor keeps links and spaces in a paragraph but not in a quote,
    and a single paragraph doesn't change its pick of the main content.
    _tidy rebuilds the quote. Quotes holding lists, headings or nested
    blocks, and quotes in list items or cells, are left to the extractor.
    """
    if not quote.text_content().strip():
        return
    if any(a.tag in _ITEMS or a.tag in ("td", "th") for a in quote.iterancestors()):
        return
    for d in quote.iterdescendants():
        if isinstance(d.tag, str) and d.tag in _BLOCKS and (
            d.tag not in _QUOTE_LINES or d.getparent() is not quote
        ):
            return
    _wrap_loose(quote)
    para = lxml_html.Element("p")
    para.text = "kerningquote%d " % n
    for i, kid in enumerate(list(quote)):
        if i:
            _append_text(para, " kerningbreak ")
        _append_text(para, kid.text)
        for child in list(kid):
            para.append(child)
    _append_text(para, " kerningquoteend%d" % n)
    para.tail = quote.tail
    quote.getparent().replace(quote, para)


def _prepare(html, base_url):
    """Unwrap images from links and <picture> so the extractor keeps them.

    Known embeds become plain-text tokens, because the extractor drops a
    paragraph that is only a link; _tidy turns them back into links.
    Comments go too: trafilatura 2.0 fails on a comment inside a table.
    Lists, quotes, captions, cells and plain <pre> are reshaped into forms
    the extractor keeps whole.
    """
    embeds = []
    try:
        tree = lxml_html.document_fromstring(html)
    except (ValueError, etree.ParserError):
        return html, embeds
    etree.strip_tags(tree, etree.Comment)
    for frame in list(tree.iter("iframe")):
        link = _embed_link(frame.get("src") or frame.get("data-src"), base_url)
        if link is None:
            frame.drop_tree()
            continue
        p = lxml_html.Element("p")
        p.text = "kerningembed%d" % len(embeds)
        p.tail = frame.tail
        frame.getparent().replace(frame, p)
        embeds.append(link)
    for pic in list(tree.iter("picture")):
        img = pic.find(".//img")
        if img is not None:
            img.tail = None
            pic.addprevious(img)
        pic.drop_tree()
    for a in list(tree.iter("a")):
        imgs = a.findall(".//img")
        if not imgs or a.text_content().strip():
            continue
        for img in imgs:
            img.tail = None
            a.addprevious(img)
        a.drop_tree()
    for img in tree.iter("img"):
        src = img.get("src") or ""
        if src and not src.startswith("data:"):
            continue
        for attr in ("data-src", "data-lazy-src", "data-original"):
            if img.get(attr):
                img.set("src", img.get(attr))
                break
    for pre in list(tree.iter("pre")):
        if pre.find(".//code") is None:
            code = lxml_html.Element("code")
            code.text, pre.text = pre.text, None
            for child in list(pre):
                code.append(child)
            pre.append(code)
    for cap in list(tree.iter("figcaption")):
        cap.tag = "p"
    for cell in list(tree.iter("td", "th")):
        etree.strip_tags(cell, *(_INLINE + _PLAIN))
    for item in list(tree.iter(*_ITEMS)):
        _flatten_item(item)
    for a in list(tree.iter("a")):
        if (a.get("href") or "").strip().startswith("#"):
            if re.search(r"\w", a.text_content()):
                a.drop_tag()
            else:
                a.drop_tree()
    _flatten_inline(tree)
    for el in list(tree.iter(*_INLINE)):
        if any(a.tag in _ITEMS for a in el.iterancestors()):
            _pin_spaces(el)
    for n, quote in enumerate(list(tree.iter("blockquote"))):
        _mark_quote(quote, n)
    return tree, embeds


def _norm(text):
    return re.sub(r"\W+", " ", (text or "").casefold()).strip()


def _same_title(heading, titles):
    h = _norm(heading)
    if len(h) < 8:
        return False
    for t in titles:
        t = _norm(t)
        if t and (h == t or t.startswith(h) or h.startswith(t)):
            return True
    return False


def _https(src):
    return "https://" + src[len("http://"):] if src.startswith("http://") else src


def _ungap(text):
    return (text or "").replace(_GAP, "")


def _untoken(text):
    if "kerningembed" in text:
        text = _EMBED_LEFTOVER.sub(" ", text)
    if "kerningquote" in text:
        text = _QUOTE_LEFTOVER.sub("", text)
    if "kerningbreak" in text:
        text = _QUOTE_BREAK.sub(" ", text)
    return _ungap(text)


def _split_at_breaks(p):
    markup = lxml_html.tostring(p, encoding="unicode", with_tail=False)
    if "kerningbreak" not in markup:
        return
    inner = markup[markup.index(">") + 1:markup.rindex("</p>")]
    for part in _QUOTE_BREAK.split(inner):
        if part.strip():
            p.addprevious(lxml_html.fragment_fromstring(part, create_parent="p"))
    p.drop_tree()


def _rebuild_quotes(body):
    """Blockquotes from the tokened paragraphs _mark_quote made. Tokens that
    didn't stay in one paragraph are only removed, by _untoken."""
    for p in list(body.iter("p")):
        text = p.text_content()
        if "kerningquote" not in text:
            continue
        if not set(_QUOTE_START.findall(text)) & set(_QUOTE_END.findall(text)):
            continue
        quote = lxml_html.Element("blockquote")
        quote.tail, p.tail = p.tail, None
        p.addprevious(quote)
        quote.append(p)
        _split_at_breaks(p)


def _tidy(body, base_url, titles, embeds=()):
    _rebuild_quotes(body)
    for el in list(body.iter()):
        m = _EMBED_TOKEN.match((el.text or "").strip()) if len(el) == 0 else None
        if m is None:
            continue
        index = int(m.group(1))
        if index >= len(embeds):
            el.drop_tree()
            continue
        el.text = None
        a = etree.SubElement(el, "a", href=embeds[index][0])
        a.text = embeds[index][1]
    for el in body.iter():
        if el.text:
            el.text = _untoken(el.text)
        if el.tail:
            el.tail = _untoken(el.tail)
    for g in list(body.iter("graphic")):
        src = (g.get("src") or "").strip()
        if not src:
            g.drop_tree()
            continue
        img = lxml_html.Element("img")
        img.set("src", _https(urljoin(base_url, src)))
        for attr in ("alt", "title"):
            if g.get(attr):
                img.set(attr, g.get(attr))
        for attr in ("width", "height"):
            if (g.get(attr) or "").isdigit():
                img.set(attr, g.get(attr))
        img.tail = g.tail
        g.getparent().replace(g, img)
    first = next(iter(body.iter("h1")), None)
    if first is not None and _same_title(first.text_content(), titles):
        first.drop_tree()
    for h in body.iter("h1"):
        h.tag = "h2"
    base = urlparse(base_url)
    for a in list(body.iter("a")):
        href = (a.get("href") or "").strip()
        target = urlparse(urljoin(base_url, href))
        in_page = bool(target.fragment) and target.netloc == base.netloc and (
            target.path in ("", "/", base.path)
        )
        if not href or in_page or target.scheme not in WEB_SCHEMES:
            a.drop_tag()
    seen = set()
    for img in list(body.iter("img")):
        src = img.get("src")
        if not src or src in seen:
            img.drop_tree()
        else:
            seen.add(src)
    for p in list(body.iter("p")):
        if not p.text_content().strip() and p.find(".//img") is None:
            p.drop_tree()


_HI_TAGS = {"#b": "strong", "#i": "em", "#u": "u", "#t": "code", "#sub": "sub", "#sup": "sup"}
_INLINE_PARENTS = {"p", "item", "cell", "head", "hi", "ref", "del", "code"}
_HEADING = re.compile(r"^h[1-6]$")


def _to_html(body):
    """trafilatura's XML body as HTML.

    trafilatura's own HTML output turns inline code into <pre>, which ends the
    paragraph around it, and leaves table rows and cells as unknown tags.
    """
    for code in body.iter("code"):
        parent = code.getparent()
        if parent is not None and parent.tag in _INLINE_PARENTS:
            code.set("data-inline", "1")
    for el in body.iter():
        tag = el.tag
        if not isinstance(tag, str) or tag == "graphic":
            continue
        attrs = dict(el.attrib)
        el.attrib.clear()
        if tag == "code":
            el.tag = "code" if attrs.get("data-inline") else "pre"
        elif tag == "hi":
            el.tag = _HI_TAGS.get(attrs.get("rend"), "em")
        elif tag == "head":
            rend = attrs.get("rend", "")
            el.tag = rend if _HEADING.match(rend) else "h3"
        elif tag == "list":
            el.tag = "ol" if attrs.get("rend") == "ol" else "ul"
        elif tag == "item":
            el.tag = "li"
        elif tag == "quote":
            el.tag = "blockquote"
        elif tag == "lb":
            el.tag = "br"
        elif tag == "row":
            el.tag = "tr"
        elif tag == "cell":
            el.tag = "th" if attrs.get("role") == "head" else "td"
        elif tag == "ref":
            el.tag = "a"
            if attrs.get("target"):
                el.set("href", attrs["target"])
    return body


def _byline(author):
    names = [n.strip() for n in re.split(r";|\s+&\s+", author or "") if n.strip()]
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + ", and " + names[-1]


def _clean_title(title, site):
    title = (title or "").strip()
    for sep in (" \u2014 ", " \u2013 ", " | ", " - ", " \u00b7 "):
        tail = sep + (site or "")
        if site and title.endswith(tail) and len(title) > len(tail):
            return title[: -len(tail)].strip()
    return title


def sanitize(html, base_url):
    """Allowlisted tags and attributes only, absolute http(s) links, new-tab links."""
    return nh3.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=WEB_SCHEMES,
        url_relative=("rewrite_with_base", base_url),
        link_rel="noopener noreferrer",
        set_tag_attribute_values=FORCED_ATTRIBUTES,
        strip_comments=True,
    )


_MIN_PARAS = 4


def _pack_article(body, url, titles, embeds, site, meta_title, byline, date):
    """Sanitized article from a tidied body, or None when it is still too short."""
    _tidy(body, url, titles, embeds)
    words = len(body.text_content().split())
    if words < MIN_WORDS:
        return None
    inner = (body.text or "") + "".join(
        lxml_html.tostring(child, encoding="unicode") for child in body
    )
    kept = date if date >= OLDEST_DATE else ""
    return {
        "title": meta_title or ((titles[0] if titles else "") or "").strip(),
        "byline": byline,
        "site": site,
        "date": kept,
        "minutes": max(1, int(round(words / float(WORDS_PER_MINUTE)))),
        "html": sanitize(unicodedata.normalize("NFC", inner), url),
    }


def _from_trafilatura(prepared, url, title, embeds, recall=False):
    doc = trafilatura.bare_extraction(
        prepared,
        url=url,
        favor_recall=recall,
        output_format="html",
        with_metadata=True,
        include_comments=False,
        include_images=True,
        include_links=True,
        include_tables=True,
        include_formatting=True,
    )
    if doc is None or getattr(doc, "body", None) is None:
        return None
    markup = etree.tostring(_to_html(doc.body), encoding="unicode", method="html")
    try:
        body = lxml_html.document_fromstring("<html>%s</html>" % markup).find("body")
    except (ValueError, etree.ParserError):
        return None
    if body is None:
        return None
    site = (_ungap(doc.sitename) or _host(url) or "").strip()
    meta_title = _clean_title(_ungap(doc.title), site)
    return _pack_article(
        body, url, [title, meta_title], embeds, site, meta_title,
        _byline(_ungap(doc.author)), doc.date or "",
    )


def _para_words(el):
    return len(" ".join(p.text_content() for p in el.xpath(".//p")).split())


def _best_block(tree):
    """The article with the most paragraph text, or main when the page has none."""
    articles = tree.xpath("//article")
    pool = articles if articles else tree.xpath("//main")
    best = None
    best_words = 0
    for el in pool:
        if len(el.xpath(".//p")) < _MIN_PARAS:
            continue
        words = _para_words(el)
        if words > best_words:
            best, best_words = el, words
    if best is None or best_words < MIN_WORDS:
        return None
    return best


def _from_block(prepared, url, title, embeds):
    if isinstance(prepared, str):
        try:
            tree = lxml_html.document_fromstring(prepared)
        except (ValueError, etree.ParserError):
            return None
    else:
        tree = prepared
    best = _best_block(tree)
    if best is None:
        return None
    body = lxml_html.fragment_fromstring(
        lxml_html.tostring(best, encoding="unicode"), create_parent="body",
    )
    site = _host(url)
    meta_title = (title or "").strip()
    return _pack_article(body, url, [title, meta_title], embeds, site, meta_title, "", "")


def extract_article(html, url, title=""):
    """Sanitized article HTML and metadata, or None for pages that aren't articles.

    The precise pass wins when it is already a full article. A thin or empty
    pass is tried again with a wider net, and then the page's own article or
    main, still only when that block clears the word floor.
    """
    if not html:
        return None
    prepared, embeds = _prepare(html, url)
    # Snapshot before the precise pass, which may rewrite the tree it is given.
    snapshot = prepared if isinstance(prepared, str) else lxml_html.tostring(
        prepared, encoding="unicode",
    )
    article = _from_trafilatura(prepared, url, title, embeds, recall=False)
    if article:
        return article
    article = _from_trafilatura(snapshot, url, title, embeds, recall=True)
    if article:
        return article
    return _from_block(snapshot, url, title, embeds)


def _is_html(headers):
    kind = _header(headers, "Content-Type").lower()
    return not kind or "html" in kind


def read_item(item, fetch=None, skip=None, summarize=None):
    """How to show one digest story: reader view, framed original, or a link.

    Only a reader-view article gets a TL;DR, so opted-out, paywalled and
    short pages never reach the model.
    """
    url = item.get("url") or ""
    out = {
        "id": item.get("id"),
        "url": url,
        "frame": False,
        "view": LINK,
        "reason": None,
        "article": None,
    }
    try:
        page = (fetch or safe_get)(url)
    except FetchError as e:
        out["reason"] = e.reason
        return out
    skip = reader_skip() if skip is None else skip
    out["frame"] = frame_allowed(page.headers)
    html = decode_html(page.body) if _is_html(page.headers) else ""
    if _skipped(url, skip) or opted_out(html, page.headers, page.url, skip):
        reason = "optout"
    elif paywalled(html):
        reason = "paywall"
    else:
        try:
            article = extract_article(html, page.url, title=item.get("title") or "")
        except Exception as e:
            sys.stderr.write("reader: could not extract %s: %s\n" % (url, e))
            article = None
        if article:
            article["tldr"] = (summarize or tldr.summarize)(url, article)
            out["view"] = READER
            out["article"] = article
            return out
        reason = "short"
    out["reason"] = reason
    out["view"] = FRAME if out["frame"] else LINK
    return out
