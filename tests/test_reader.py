import importlib.util
import io
import json
import os
import socket
import tempfile
import unittest
from unittest.mock import patch

from requests.structures import CaseInsensitiveDict

from kerning_lib import reader
from kerning_lib.http import parse_read_query

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SPEC = importlib.util.spec_from_file_location("api_read", os.path.join(_ROOT, "api", "read.py"))
api_read = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(api_read)


BASE = "https://example.com/posts/spacing"

SENTENCES = [
    "Typography is the craft of arranging type so that written language reads clearly and looks considered on the page.",
    "Good spacing gives each line room to breathe, and a steady rhythm helps the eye travel from one line to the next.",
    "A comfortable measure keeps lines between sixty and seventy-five characters, which most readers find easy to follow.",
    "Leading that is too tight makes paragraphs feel dense, while leading that is too loose breaks the text into stripes.",
    "Designers often set a baseline grid so headings, body copy and captions share one vertical rhythm across the layout.",
    "Contrast matters as much as size, because a light grey on a pale background quietly excludes many people from reading.",
    "Hierarchy comes from a few deliberate steps in size and weight rather than from many small differences nobody notices.",
    "When a page respects these basics, readers stop noticing the typography and simply take in what the writer meant.",
    "Every choice here is a trade-off, and the best typographers test their settings with real content on real screens.",
    "Small details like hanging punctuation and true apostrophes signal care, even when readers cannot name what they see.",
    "Responsive type adjusts the scale for small screens so headings stay proportionate without crowding the first lines.",
    "Finally, accessibility settings such as larger text should reflow gracefully instead of clipping words at the edges.",
]


def _para(i, n=3):
    return " ".join(SENTENCES[(i + k) % len(SENTENCES)] for k in range(n))


ARTICLE = """<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8">
<title>Spacing that reads well \u2014 Example Journal</title>
<meta property="og:site_name" content="Example Journal">
<meta name="author" content="Ada Lovelace">
<meta property="article:published_time" content="2026-11-20T09:00:00Z">
<style>body {{ color: red }}</style>
<script>window.evil = 1</script>
</head><body>
<nav><a href="/">Home</a> <a href="/about">About</a></nav>
<article>
<h1>Spacing that reads well</h1>
<p>{p1} <a href="/guides/rhythm">Read the rhythm guide</a>.</p>
<p onclick="steal()">{p2}<sup><a href="#fn1">1</a></sup></p>
<figure><img src="/img/grid.png" alt="A baseline grid"></figure>
<h2>Measure</h2>
<p>{p3} <a href="javascript:alert(1)">Click here</a></p>
<div class="captioned-image-container"><figure><a class="image-link" href="https://cdn.example.com/full.jpeg"><div class="inset"><picture><source type="image/webp" srcset="https://cdn.example.com/a.webp 1x"><img src="https://cdn.example.com/a.jpeg" alt="Wrapped" width="1456" height="819"></picture><div class="expand"><button><svg viewBox="0 0 1 1"></svg></button></div></div></a></figure></div>
<p>{p4}</p>
<div class="youtube-wrap"><div class="youtube-inner"><iframe src="https://www.youtube-nocookie.com/embed/8q0pwh98qmU?rel=0" width="728" height="409"></iframe></div></div>
<iframe src="https://ads.example.net/slot"></iframe>
<ul><li>{li1}</li><li>{li2}</li></ul>
<blockquote><p>{quote}</p></blockquote>
<p>{p5}</p>
</article>
<footer><p>Copyright Example Journal</p></footer>
</body></html>
""".format(
    p1=_para(0), p2=_para(3), p3=_para(6), p4=_para(9), p5=_para(2),
    li1=SENTENCES[4], li2=SENTENCES[5], quote=SENTENCES[7],
)

SHORT = "<html><body><article><h1>Hi</h1><p>Only a few words live here.</p></article></body></html>"


def _page(body, headers=None, url=BASE):
    if isinstance(body, str):
        body = body.encode("utf-8")
    base = {"Content-Type": "text/html; charset=utf-8"}
    base.update(headers or {})
    return reader.Page(url, 200, CaseInsensitiveDict(base), body)


class FakeResponse(object):
    def __init__(self, status=200, headers=None, body=b""):
        self.status_code = status
        self.headers = CaseInsensitiveDict(headers or {})
        self._body = body
        self.closed = False

    def iter_content(self, size):
        for i in range(0, len(self._body), size):
            yield self._body[i:i + size]

    def close(self):
        self.closed = True


class FakeSession(object):
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append(url)
        return self.responses.pop(0)


def fake_dns(table):
    def getaddrinfo(host, port, *args, **kwargs):
        if host not in table:
            raise socket.gaierror("unknown host")
        ip = table[host]
        family = socket.AF_INET6 if ":" in ip else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (ip, port))]
    return getaddrinfo


class FrameAllowedTests(unittest.TestCase):
    def test_no_headers_allow_framing(self):
        self.assertTrue(reader.frame_allowed({}))
        self.assertTrue(reader.frame_allowed({"Content-Security-Policy": "default-src 'self'"}))

    def test_x_frame_options_blocks(self):
        for value in ("DENY", "SAMEORIGIN", "deny", "ALLOW-FROM https://a.example", "SAMEORIGIN, SAMEORIGIN"):
            self.assertFalse(reader.frame_allowed({"X-Frame-Options": value}), value)
        self.assertFalse(reader.frame_allowed({"x-frame-options": "DENY"}))

    def test_invalid_x_frame_options_is_ignored(self):
        self.assertTrue(reader.frame_allowed({"X-Frame-Options": "ALLOWALL"}))

    def test_frame_ancestors(self):
        cases = {
            "frame-ancestors 'self'": False,
            "frame-ancestors 'none'": False,
            "frame-ancestors 'self' https://*.substack.com https://substack.com": False,
            "frame-ancestors https://kasturi.live": False,
            "frame-ancestors *": True,
            "frame-ancestors https:": True,
            "frame-ancestors 'self' https://www.kerningdigest.com": True,
            "frame-ancestors *.kerningdigest.com": True,
            "frame-ancestors kerningdigest.com": True,
            "default-src 'self'; frame-ancestors 'self'; img-src *": False,
        }
        for policy, expected in cases.items():
            self.assertEqual(reader.frame_allowed({"Content-Security-Policy": policy}), expected, policy)

    def test_frame_ancestors_wins_over_x_frame_options(self):
        headers = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors *"}
        self.assertTrue(reader.frame_allowed(headers))
        headers = {"X-Frame-Options": "ALLOWALL", "Content-Security-Policy": "frame-ancestors 'none'"}
        self.assertFalse(reader.frame_allowed(headers))

    def test_every_merged_policy_must_allow(self):
        merged = "frame-ancestors *, frame-ancestors 'self'"
        self.assertFalse(reader.frame_allowed({"Content-Security-Policy": merged}))


class PaywallTests(unittest.TestCase):
    def test_json_ld_not_free(self):
        for flag in ("false", '"False"', '"false"'):
            html = '<script type="application/ld+json">{"@type": "NewsArticle", "isAccessibleForFree": %s}</script>' % flag
            self.assertTrue(reader.paywalled(html), flag)
        graph = {"@graph": [{"@type": "WebPage"}, {"@type": "Article", "isAccessibleForFree": False}]}
        html = '<script type="application/ld+json">%s</script>' % json.dumps(graph)
        self.assertTrue(reader.paywalled(html))

    def test_free_json_ld_and_broken_json(self):
        html = '<script type="application/ld+json">{"isAccessibleForFree": true}</script>'
        self.assertFalse(reader.paywalled(html))
        self.assertFalse(reader.paywalled('<script type="application/ld+json">{not json</script>'))
        self.assertFalse(reader.paywalled(""))

    def test_substack_audience(self):
        self.assertTrue(reader.paywalled('window._preloads = JSON.parse("{\\"audience\\":\\"only_paid\\"}")'))
        self.assertTrue(reader.paywalled('{"audience":"founding"}'))
        self.assertFalse(reader.paywalled('{"audience":"everyone"}'))

    def test_paywall_block_needs_the_exact_class(self):
        self.assertTrue(reader.paywalled('<div class="paywall"><h2>Subscribe</h2></div>'))
        self.assertTrue(reader.paywalled('<div class="post paywall"></div>'))
        self.assertFalse(reader.paywalled('<div class="paywall-jump"></div>'))
        self.assertFalse(reader.paywalled('<div class="no-paywall-banner"></div>'))


class OptOutTests(unittest.TestCase):
    def test_robots_meta_noarchive(self):
        self.assertTrue(reader.opted_out('<meta name="robots" content="noarchive">', {}, BASE, skip=[]))
        self.assertTrue(reader.opted_out("<meta content='index, noarchive' name='robots'>", {}, BASE, skip=[]))
        self.assertFalse(reader.opted_out('<meta name="googlebot" content="noarchive">', {}, BASE, skip=[]))
        self.assertFalse(reader.opted_out('<meta name="robots" content="">', {}, BASE, skip=[]))

    def test_x_robots_tag(self):
        self.assertTrue(reader.opted_out("", {"X-Robots-Tag": "noarchive"}, BASE, skip=[]))
        self.assertTrue(reader.opted_out("", {"x-robots-tag": "googlebot: noarchive"}, BASE, skip=[]))
        self.assertFalse(reader.opted_out("", {"X-Robots-Tag": "noindex"}, BASE, skip=[]))

    def test_skip_list_matches_domain_and_subdomains(self):
        skip = ["news.ycombinator.com", "example.org"]
        self.assertTrue(reader.opted_out("", {}, "https://news.ycombinator.com/item?id=1", skip=skip))
        self.assertTrue(reader.opted_out("", {}, "https://www.example.org/a", skip=skip))
        self.assertTrue(reader.opted_out("", {}, "https://blog.example.org/a", skip=skip))
        self.assertFalse(reader.opted_out("", {}, "https://notexample.org/a", skip=skip))

    def test_reader_skip_reads_quality_json(self):
        with tempfile.TemporaryDirectory() as root:
            path = os.path.join(root, "quality.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"reader_skip": ["News.YCombinator.com", ".example.org"]}, fh)
            self.assertEqual(reader.reader_skip(path), ["news.ycombinator.com", "example.org"])
            self.assertEqual(reader.reader_skip(os.path.join(root, "missing.json")), [])
        self.assertIn("news.ycombinator.com", reader.reader_skip())


class SanitizeTests(unittest.TestCase):
    def test_strips_scripts_handlers_and_frames(self):
        dirty = (
            '<p onclick="x()" style="color:red">Hi <a href="javascript:alert(1)">j</a>'
            '<img src="/a.png" onerror="alert(1)" alt="a"></p>'
            "<script>alert(1)</script><style>p{}</style><iframe src=\"https://e.example\"></iframe>"
            '<svg><script>alert(2)</script></svg><object data="x.swf"></object>'
            '<form action="/x"><input name="q"></form><h1>Title</h1>'
        )
        clean = reader.sanitize(dirty, BASE)
        for bad in ("onclick", "onerror", "style", "javascript:", "<script", "<iframe", "<svg",
                    "<object", "<form", "<input", "alert(", "<h1"):
            self.assertNotIn(bad, clean)
        self.assertIn('src="https://example.com/a.png"', clean)
        self.assertIn('loading="lazy"', clean)
        self.assertIn('referrerpolicy="no-referrer"', clean)

    def test_links_open_in_a_new_tab(self):
        clean = reader.sanitize('<p><a href="/guide">Guide</a></p>', BASE)
        self.assertIn('href="https://example.com/guide"', clean)
        self.assertIn('target="_blank"', clean)
        self.assertIn('rel="noopener noreferrer"', clean)


class ExtractTests(unittest.TestCase):
    def setUp(self):
        self.article = reader.extract_article(ARTICLE, BASE, title="Spacing that reads well")

    def test_metadata(self):
        a = self.article
        self.assertIsNotNone(a)
        self.assertEqual(a["title"], "Spacing that reads well")
        self.assertEqual(a["byline"], "Ada Lovelace")
        self.assertEqual(a["site"], "Example Journal")
        self.assertEqual(a["date"], "2026-11-20")
        self.assertGreaterEqual(a["minutes"], 1)

    def test_body_is_clean(self):
        html = self.article["html"]
        for bad in ("<script", "window.evil", "<style", "onclick", "steal(", "javascript:",
                    "<iframe", "ads.example.net", "<h1", "fn1", "<svg", "<button"):
            self.assertNotIn(bad, html)
        self.assertNotIn("<h2>Spacing that reads well</h2>", html)
        self.assertIn("<h2>Measure</h2>", html)

    def test_images_links_and_embeds(self):
        html = self.article["html"]
        self.assertIn('src="https://example.com/img/grid.png"', html)
        self.assertIn('src="https://cdn.example.com/a.jpeg"', html)
        self.assertIn('href="https://example.com/guides/rhythm"', html)
        self.assertIn('href="https://www.youtube.com/watch?v=8q0pwh98qmU"', html)
        self.assertIn("Watch the video on YouTube", html)
        self.assertNotIn("kerningembed", html)
        self.assertIn('target="_blank"', html)

    def test_short_pages_are_not_articles(self):
        self.assertIsNone(reader.extract_article(SHORT, BASE))
        self.assertIsNone(reader.extract_article("", BASE))

    def test_a_missed_article_is_kept_from_main(self):
        paras = "".join("<p>%s</p>" % _para(i) for i in range(6))
        page = (
            "<html><body><main><h1>A missed essay</h1>%s"
            "<script>alert(1)</script></main></body></html>" % paras
        )
        with patch("kerning_lib.reader.trafilatura.bare_extraction", return_value=None) as extract:
            article = reader.extract_article(page, BASE, title="A missed essay")
        self.assertEqual(
            [call.kwargs.get("favor_recall") for call in extract.call_args_list],
            [False, True],
        )
        self.assertIsNotNone(article)
        self.assertIn("Typography is the craft", article["html"])
        self.assertNotIn("alert", article["html"])
        self.assertNotIn("<h1", article["html"])

    def test_a_short_block_stays_empty(self):
        page = (
            "<html><body><main><p>One.</p><p>Two.</p><p>Three.</p>"
            "<p>Four short lines.</p></main></body></html>"
        )
        with patch("kerning_lib.reader.trafilatura.bare_extraction", return_value=None):
            self.assertIsNone(reader.extract_article(page, BASE, title="Short"))

    def test_a_short_article_does_not_borrow_main(self):
        paras = "".join("<p>%s</p>" % _para(i) for i in range(6))
        page = "<html><body><article><p>Only a note.</p></article><main>%s</main></body></html>" % paras
        with patch("kerning_lib.reader.trafilatura.bare_extraction", return_value=None):
            self.assertIsNone(reader.extract_article(page, BASE, title="Catalog"))

    def test_code_lists_and_tables_keep_their_structure(self):
        page = ("<html><head><title>Mixins</title></head><body><article><h1>Mixins</h1>"
                "<p>%s</p>"
                "<p>Instead of the value <code>red</code>, a mixin returns <code>color: red</code> "
                "and more. Press <kbd>Tab</kbd> to move on. %s</p>"
                "<pre><code>.card {\n  @apply --rounded;\n}</code></pre>"
                "<ol><li>%s</li><li>%s</li></ol>"
                "<table><tr><th>Step</th><th>Size</th></tr><tr><td>Body</td><td>16px</td></tr>"
                "<tr><td>Heading</td><td>24px</td></tr></table>"
                "<p>%s</p></article></body></html>") % (
            _para(0), _para(3, 2), SENTENCES[5], SENTENCES[6], _para(6))
        html = reader.extract_article(page, BASE)["html"]
        self.assertIn("Instead of the value <code>red</code>, a mixin returns <code>color: red</code>", html)
        self.assertIn("Press <code>Tab</code>", html)
        self.assertIn("<pre><code>.card {", html)
        self.assertRegex(html, r"<ol>\s*<li>")
        self.assertRegex(html, r"<th>Step</th>\s*<th>Size</th>")
        self.assertIn("<td>16px</td>", html)

    def test_comments_inside_tables(self):
        page = ("<html><body><article><h1>Fonts</h1><p>%s</p>"
                "<table><!-- rows --><tr><td>Regular</td><td>400</td></tr><!-- end --></table>"
                "<p>%s</p></article></body></html>") % (_para(0, 6), _para(6, 6))
        article = reader.extract_article(page, BASE)
        self.assertIsNotNone(article)
        self.assertIn("<td>Regular</td>", article["html"])
        self.assertNotIn("<!--", article["html"])

    def _extract(self, middle):
        page = ("<html><body><article><h1>Fonts</h1><p>%s</p>%s<p>%s</p></article></body></html>"
                % (_para(0, 6), middle, _para(6, 6)))
        return reader.extract_article(page, BASE)["html"]

    def test_list_items_keep_spaces_and_order(self):
        html = self._extract(
            "<ul><li><p><strong>Show the range.</strong><span> Bake examples</span> into the "
            "<em>interface</em> now.</p><p>Then test it.</p></li>"
            '<li>Use <a href="https://example.com/c"><code>clamp()</code> today</a> for type.</li></ul>'
            '<dl><dt>Term</dt><dd>Means <a href="https://example.com/d">this</a> and <em>that</em> too.</dd></dl>')
        self.assertIn("<strong>Show the range.</strong> Bake examples into the <em>interface</em> now."
                      "<br>Then test it.", html)
        self.assertRegex(html, r'Use <a href="https://example.com/c"[^>]*>clamp\(\) today</a> for type\.')
        self.assertRegex(html, r'Means <a href="https://example.com/d"[^>]*>this</a> and <em>that</em> too\.')
        self.assertNotIn("\u2063", html)

    def test_nested_inline_tags_keep_the_paragraph_whole(self):
        html = self._extract(
            '<p>See the <a href="https://example.com/a"><code>container-type</code> reference</a>, the value '
            "<em>applies style</em> and <a href=\"https://example.com/b\">the guide</a> lists it."
            '<sup><a href="#fn1">1</a></sup></p>'
            '<p><strong><a href="https://example.com/h">A visual history</a><br></strong>'
            "<span>Designer Marcin collected guides.</span></p>"
            '<h2 id="measure">Measure <a href="#measure">\u00b6</a></h2><p>%s</p>' % _para(2, 2))
        self.assertIn("<h2>Measure</h2>", html)
        self.assertRegex(html, r'<p>See the <a href="https://example.com/a"[^>]*>container-type reference</a>, '
                               r'the value <em>applies style</em> and <a href="https://example.com/b"[^>]*>the guide</a> '
                               r"lists it\.<sup>1</sup></p>")
        self.assertRegex(html, r'<a href="https://example.com/h"[^>]*>A visual history</a><br>Designer Marcin')

    def test_quotes_keep_links_and_paragraphs(self):
        html = self._extract(
            '<blockquote><p>Expansion of <a href="https://lobste.rs/s/x">my rant</a> about Tufte.</p>'
            "<p>Second <em>quoted</em> paragraph.</p></blockquote>"
            "<p>%s</p>"
            "<blockquote>A confident answer <em>and</em> a correct one.</blockquote>"
            "<blockquote><p>Steps:</p><ul><li>Measure the line</li><li>Set the leading</li></ul></blockquote>"
            "<ol><li>Write the note inline: <blockquote><p>Sidenotes sit in the margin.</p></blockquote></li>"
            "<li>Then style it.</li></ol>"
            % _para(3, 2))
        self.assertRegex(html, r'<blockquote>\s*<p>Expansion of <a href="https://lobste.rs/s/x"[^>]*>my rant</a> '
                               r"about Tufte\.</p>\s*<p>Second <em>quoted</em> paragraph\.</p>\s*</blockquote>")
        self.assertRegex(html, r"<blockquote>\s*<p>A confident answer <em>and</em> a correct one\.</p>\s*</blockquote>")
        self.assertIn("Set the leading", html)
        self.assertIn("Sidenotes sit in the margin.", html)
        self.assertNotRegex(html, r"<blockquote>\s*<[ou]l>")
        for token in ("kerningquote", "kerningbreak"):
            self.assertNotIn(token, html)

    def test_a_quote_goes_to_the_extractor_as_one_paragraph(self):
        # trafilatura takes the first container that yields two elements as the
        # article, so a quote card split into paragraphs could pass for one.
        tree, _ = reader._prepare("<html><body><article><blockquote><p>Short praise.</p>"
                                  "<p>Jane Doe</p></blockquote></article></body></html>", BASE)
        self.assertEqual([el.tag for el in tree.find(".//article")], ["p"])

    def test_cells_captions_and_plain_pre_keep_their_text(self):
        html = self._extract(
            "<table><tr><th>Name</th><th>Use</th></tr>"
            '<tr><td>See <a href="https://example.com/k">Kyo</a> site</td><td><code>16px</code> body</td></tr>'
            "<tr><td>Caption</td><td>12px</td></tr></table>"
            '<figure><img src="https://example.com/a.png" alt="A grid">'
            '<figcaption>Photo by <a href="https://example.com/n">Name</a> on Unsplash</figcaption></figure>'
            "<pre>plain text\n  indented line</pre>")
        self.assertIn("<td>See Kyo site</td>", html)
        self.assertIn("<td>16px body</td>", html)
        self.assertIn("<td>12px</td>", html)
        self.assertRegex(html, r'Photo by <a href="https://example.com/n"[^>]*>Name</a> on Unsplash')
        self.assertIn("<pre><code>plain text\n  indented line</code></pre>", html)

    def test_byline_and_title_helpers(self):
        self.assertEqual(reader._byline("Kate Moran; Maria Rosala"), "Kate Moran and Maria Rosala")
        self.assertEqual(reader._byline("A; B; C"), "A, B, and C")
        self.assertEqual(reader._byline(""), "")
        self.assertEqual(reader._clean_title("Post \u2014 Smashing Magazine", "Smashing Magazine"), "Post")
        self.assertEqual(reader._clean_title("Smashing Magazine", "Smashing Magazine"), "Smashing Magazine")


class SafeGetTests(unittest.TestCase):
    def test_public_page(self):
        session = FakeSession(FakeResponse(200, {"Content-Type": "text/html"}, b"<p>hi</p>"))
        with patch("kerning_lib.reader.socket.getaddrinfo", fake_dns({"example.com": "93.184.216.34"})):
            page = reader.safe_get("https://example.com/a", session=session)
        self.assertEqual(page.body, b"<p>hi</p>")
        self.assertEqual(page.url, "https://example.com/a")
        self.assertEqual(session.calls, ["https://example.com/a"])

    def test_refuses_non_public_addresses(self):
        for ip in ("10.0.0.5", "127.0.0.1", "169.254.169.254", "192.168.1.2", "::1", "::ffff:10.0.0.1", "100.64.0.1"):
            session = FakeSession()
            with patch("kerning_lib.reader.socket.getaddrinfo", fake_dns({"inside.example": ip})):
                with self.assertRaises(reader.FetchError) as ctx:
                    reader.safe_get("https://inside.example/", session=session)
            self.assertEqual(ctx.exception.reason, "fetch_failed", ip)
            self.assertEqual(session.calls, [], ip)

    def test_checks_every_redirect_hop(self):
        session = FakeSession(FakeResponse(302, {"Location": "http://metadata.example/latest"}))
        dns = fake_dns({"example.com": "93.184.216.34", "metadata.example": "169.254.169.254"})
        with patch("kerning_lib.reader.socket.getaddrinfo", dns):
            with self.assertRaises(reader.FetchError):
                reader.safe_get("https://example.com/a", session=session)
        self.assertEqual(session.calls, ["https://example.com/a"])

    def test_follows_relative_redirects(self):
        session = FakeSession(
            FakeResponse(301, {"Location": "/b"}),
            FakeResponse(200, {"Content-Type": "text/html"}, b"ok"),
        )
        with patch("kerning_lib.reader.socket.getaddrinfo", fake_dns({"example.com": "93.184.216.34"})):
            page = reader.safe_get("https://example.com/a", session=session)
        self.assertEqual(page.url, "https://example.com/b")
        self.assertEqual(session.calls, ["https://example.com/a", "https://example.com/b"])

    def test_too_many_redirects(self):
        loops = [FakeResponse(302, {"Location": "/again"}) for _ in range(reader.MAX_REDIRECTS + 1)]
        with patch("kerning_lib.reader.socket.getaddrinfo", fake_dns({"example.com": "93.184.216.34"})):
            with self.assertRaises(reader.FetchError) as ctx:
                reader.safe_get("https://example.com/a", session=FakeSession(*loops))
        self.assertEqual(ctx.exception.reason, "fetch_failed")

    def test_bot_walls_are_blocked(self):
        for status in (401, 403, 429):
            with patch("kerning_lib.reader.socket.getaddrinfo", fake_dns({"example.com": "93.184.216.34"})):
                with self.assertRaises(reader.FetchError) as ctx:
                    reader.safe_get("https://example.com/a", session=FakeSession(FakeResponse(status)))
            self.assertEqual(ctx.exception.reason, "blocked")

    def test_errors_and_oversized_pages_fail(self):
        big = FakeResponse(200, {"Content-Length": str(reader.MAX_BYTES + 1)})
        streamed = FakeResponse(200, {}, b"x" * (reader.MAX_BYTES + 1))
        for resp in (FakeResponse(500), FakeResponse(404), big, streamed):
            with patch("kerning_lib.reader.socket.getaddrinfo", fake_dns({"example.com": "93.184.216.34"})):
                with self.assertRaises(reader.FetchError) as ctx:
                    reader.safe_get("https://example.com/a", session=FakeSession(resp))
            self.assertEqual(ctx.exception.reason, "fetch_failed")
            self.assertTrue(resp.closed)

    def test_only_web_addresses(self):
        for url in ("ftp://example.com/a", "file:///etc/passwd", "", "https://"):
            with self.assertRaises(reader.FetchError):
                reader.safe_get(url, session=FakeSession())

    def test_unresolvable_host(self):
        with patch("kerning_lib.reader.socket.getaddrinfo", fake_dns({})):
            with self.assertRaises(reader.FetchError):
                reader.safe_get("https://nowhere.example/", session=FakeSession())


class FindItemTests(unittest.TestCase):
    DIGEST = {
        "cadences": {
            "daily": {"items": [{"id": "aaaaaaaaaaaa", "url": "https://a.example/"}]},
            "monthly": {
                "items": [],
                "candidates": [{"id": "bbbbbbbbbbbb", "url": "https://b.example/"}],
            },
        },
        "items": [{"id": "cccccccccccc", "url": "https://c.example/"}],
    }

    def test_finds_picks_candidates_and_legacy_items(self):
        for item_id, url in (("aaaaaaaaaaaa", "https://a.example/"),
                             ("bbbbbbbbbbbb", "https://b.example/"),
                             ("cccccccccccc", "https://c.example/")):
            self.assertEqual(reader.find_item(self.DIGEST, item_id)["url"], url)

    def test_unknown_or_malformed_ids(self):
        self.assertIsNone(reader.find_item(self.DIGEST, "dddddddddddd"))
        for bad in ("", "AAAAAAAAAAAA", "aaaa", "aaaaaaaaaaaa/", "https://a.example/", None):
            self.assertIsNone(reader.find_item(self.DIGEST, bad))
        self.assertIsNone(reader.find_item(None, "aaaaaaaaaaaa"))


class ReadItemTests(unittest.TestCase):
    ITEM = {"id": "aaaaaaaaaaaa", "url": BASE, "title": "Spacing that reads well"}
    TLDR = "Spacing gives each line room to breathe."

    def read(self, page_or_error, skip=()):
        def fetch(url):
            if isinstance(page_or_error, Exception):
                raise page_or_error
            return page_or_error

        def summarize(url, article):
            self.asked.append((url, article["title"]))
            return self.TLDR

        self.asked = []
        return reader.read_item(dict(self.ITEM), fetch=fetch, skip=list(skip), summarize=summarize)

    def test_free_article_gets_reader_view(self):
        out = self.read(_page(ARTICLE))
        self.assertEqual(out["view"], reader.READER)
        self.assertTrue(out["frame"])
        self.assertIsNone(out["reason"])
        self.assertEqual(out["id"], "aaaaaaaaaaaa")
        self.assertEqual(out["url"], BASE)
        self.assertIn("<h2>Measure</h2>", out["article"]["html"])
        self.assertEqual(out["article"]["tldr"], self.TLDR)
        self.assertEqual(self.asked, [(BASE, "Spacing that reads well")])

    def test_only_reader_articles_are_summarized(self):
        paid = ARTICLE.replace("<article>", '<article><div class="paywall"></div>')
        for page in (_page(paid), _page(SHORT), _page(ARTICLE, {"X-Robots-Tag": "noarchive"}),
                     reader.FetchError("blocked")):
            out = self.read(page)
            self.assertIsNone(out["article"])
            self.assertEqual(self.asked, [])

    def test_the_tldr_module_writes_it_by_default(self):
        with patch.object(reader.tldr, "summarize", return_value=self.TLDR) as summarize:
            out = reader.read_item(dict(self.ITEM), fetch=lambda url: _page(ARTICLE), skip=[])
        self.assertEqual(out["article"]["tldr"], self.TLDR)
        summarize.assert_called_once()
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            out = reader.read_item(dict(self.ITEM), fetch=lambda url: _page(ARTICLE), skip=[])
        self.assertEqual(out["article"]["tldr"], "")

    def test_paywalled_article_shows_the_original(self):
        paid = ARTICLE.replace("<article>", '<article><div class="paywall"></div>')
        framed = self.read(_page(paid))
        self.assertEqual((framed["view"], framed["reason"]), (reader.FRAME, "paywall"))
        self.assertIsNone(framed["article"])
        linked = self.read(_page(paid, {"X-Frame-Options": "SAMEORIGIN"}))
        self.assertEqual((linked["view"], linked["frame"]), (reader.LINK, False))

    def test_opted_out_domains(self):
        out = self.read(_page(ARTICLE), skip=["example.com"])
        self.assertEqual((out["view"], out["reason"]), (reader.FRAME, "optout"))
        out = self.read(_page(ARTICLE, {"X-Robots-Tag": "noarchive"}))
        self.assertEqual(out["reason"], "optout")

    def test_short_and_non_html_pages(self):
        out = self.read(_page(SHORT, {"Content-Security-Policy": "frame-ancestors 'none'"}))
        self.assertEqual((out["view"], out["reason"]), (reader.LINK, "short"))
        pdf = self.read(_page(b"%PDF-1.7", {"Content-Type": "application/pdf"}))
        self.assertEqual((pdf["view"], pdf["reason"]), (reader.FRAME, "short"))

    def test_fetch_failures_link_out(self):
        for reason in ("blocked", "fetch_failed"):
            out = self.read(reader.FetchError(reason))
            self.assertEqual((out["view"], out["reason"], out["frame"]), (reader.LINK, reason, False))

    def test_extraction_errors_fall_back_to_the_original(self):
        with patch("kerning_lib.reader.extract_article", side_effect=RuntimeError("boom")):
            out = self.read(_page(ARTICLE))
        self.assertEqual((out["view"], out["reason"]), (reader.FRAME, "short"))


class ReadRequest(api_read.handler):
    def __init__(self, path):
        self.path = path
        self.wfile = io.BytesIO()
        self.status = None
        self.sent = {}

    def send_response(self, code, message=None):
        self.status = code

    def send_header(self, key, value):
        self.sent[key] = value

    def end_headers(self):
        pass

    def json(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class ReadQueryTests(unittest.TestCase):
    def test_parse_read_query_allows_id_and_current_version(self):
        self.assertEqual(parse_read_query("id=aaaaaaaaaaaa"), {"id": "aaaaaaaaaaaa", "v": None})
        self.assertEqual(parse_read_query("id=aaaaaaaaaaaa&v=3"), {"id": "aaaaaaaaaaaa", "v": "3"})

    def test_parse_read_query_rejects_cache_busting_shapes(self):
        for query in (
            "id=aaaaaaaaaaaa&n=1",
            "id=aaaaaaaaaaaa&id=bbbbbbbbbbbb",
            "id=aaaaaaaaaaaa&v=9",
            "id=aaaaaaaaaaaa&v=",
            "",
        ):
            self.assertIsNone(parse_read_query(query), query)


class ReadHandlerTests(unittest.TestCase):
    DIGEST = {"cadences": {"weekly": {"items": [{"id": "aaaaaaaaaaaa", "url": "https://a.example/"}]}}}

    def setUp(self):
        api_read._memo.update(at=0.0, data=None)
        env = patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)

    def get(self, query, digest=None, payload=None):
        req = ReadRequest("/api/read" + query)
        result = payload or {"id": "aaaaaaaaaaaa", "view": "reader", "reason": None}
        with patch.object(api_read, "fetch_digest", return_value=digest or self.DIGEST) as fetch, \
                patch.object(api_read, "read_item", return_value=result) as read:
            req.do_GET()
        return req, fetch, read

    def test_bad_ids_are_rejected_without_fetching(self):
        for query in ("", "?id=", "?id=AAAAAAAAAAAA", "?id=https://evil.example/", "?url=https://a.example/"):
            req, fetch, read = self.get(query)
            self.assertEqual(req.status, 400, query)
            self.assertEqual(req.sent["Cache-Control"], "no-store")
            fetch.assert_not_called()
            read.assert_not_called()

    def test_extra_duplicate_and_wrong_version_are_rejected_without_fetching(self):
        for query in (
            "?id=aaaaaaaaaaaa&url=https://evil.example/",
            "?id=aaaaaaaaaaaa&x=1",
            "?id=aaaaaaaaaaaa&id=aaaaaaaaaaaa",
            "?id=aaaaaaaaaaaa&v=3&v=3",
            "?id=aaaaaaaaaaaa&v=4",
            "?id=aaaaaaaaaaaa&v=2",
            "?v=3",
        ):
            req, fetch, read = self.get(query)
            self.assertEqual(req.status, 400, query)
            self.assertEqual(req.json(), {"error": "bad-query"})
            self.assertEqual(req.sent["Cache-Control"], "no-store")
            fetch.assert_not_called()
            read.assert_not_called()

    def test_current_read_version_is_accepted(self):
        req, _, read = self.get("?id=aaaaaaaaaaaa&v=3")
        self.assertEqual(req.status, 200)
        read.assert_called_once()

    def test_unknown_id_is_not_found(self):
        req, _, read = self.get("?id=bbbbbbbbbbbb")
        self.assertEqual(req.status, 404)
        self.assertEqual(req.json(), {"error": "not-in-digest"})
        self.assertEqual(req.sent["Cache-Control"], api_read.MISSING_CACHE)
        read.assert_not_called()

    def test_known_id_is_read_and_cached_at_the_edge(self):
        req, _, read = self.get("?id=aaaaaaaaaaaa")
        self.assertEqual(req.status, 200)
        self.assertEqual(req.json()["view"], "reader")
        read.assert_called_once_with({"id": "aaaaaaaaaaaa", "url": "https://a.example/"})
        self.assertEqual(req.sent["Cache-Control"], api_read.READ_CACHE)
        self.assertEqual(req.sent["X-Robots-Tag"], "noindex")
        self.assertNotIn("Access-Control-Allow-Origin", req.sent)

    def test_fetch_failures_are_cached_briefly(self):
        payload = {"id": "aaaaaaaaaaaa", "view": "link", "reason": "fetch_failed"}
        req, _, _ = self.get("?id=aaaaaaaaaaaa", payload=payload)
        self.assertEqual(req.sent["Cache-Control"], api_read.RETRY_CACHE)
        blocked = dict(payload, reason="blocked")
        req, _, _ = self.get("?id=aaaaaaaaaaaa", payload=blocked)
        self.assertEqual(req.sent["Cache-Control"], api_read.READ_CACHE)

    def test_a_missing_tldr_is_retried_soon_when_the_key_is_set(self):
        article = {"html": "<p>Hi</p>", "tldr": ""}
        payload = {"id": "aaaaaaaaaaaa", "view": "reader", "reason": None, "article": article}
        req, _, _ = self.get("?id=aaaaaaaaaaaa", payload=payload)
        self.assertEqual(req.sent["Cache-Control"], api_read.READ_CACHE)
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}):
            req, _, _ = self.get("?id=aaaaaaaaaaaa", payload=payload)
            self.assertEqual(req.sent["Cache-Control"], api_read.RETRY_CACHE)
            done = dict(payload, article=dict(article, tldr="Hi, briefly."))
            req, _, _ = self.get("?id=aaaaaaaaaaaa", payload=done)
            self.assertEqual(req.sent["Cache-Control"], api_read.READ_CACHE)
            linked = {"id": "aaaaaaaaaaaa", "view": "link", "reason": "paywall", "article": None}
            req, _, _ = self.get("?id=aaaaaaaaaaaa", payload=linked)
            self.assertEqual(req.sent["Cache-Control"], api_read.READ_CACHE)

    def test_digest_errors_are_not_cached(self):
        req = ReadRequest("/api/read?id=aaaaaaaaaaaa")
        with patch.object(api_read, "fetch_digest", side_effect=RuntimeError("down")):
            req.do_GET()
        self.assertEqual(req.status, 502)
        self.assertEqual(req.json(), {"error": "server-error"})
        self.assertEqual(req.sent["Cache-Control"], "no-store")

    def test_digest_is_memoized_and_refreshed_on_a_stale_miss(self):
        newer = {"cadences": {"daily": {"items": [{"id": "bbbbbbbbbbbb", "url": "https://b.example/"}]}}}
        with patch.object(api_read, "fetch_digest", side_effect=[self.DIGEST, newer]) as fetch:
            self.assertIsNotNone(api_read.lookup("aaaaaaaaaaaa", now=1000.0))
            self.assertIsNotNone(api_read.lookup("aaaaaaaaaaaa", now=1100.0))
            self.assertEqual(fetch.call_count, 1)
            self.assertIsNone(api_read.lookup("cccccccccccc", now=1030.0))
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(api_read.lookup("bbbbbbbbbbbb", now=1200.0)["url"], "https://b.example/")
            self.assertEqual(fetch.call_count, 2)


if __name__ == "__main__":
    unittest.main()
