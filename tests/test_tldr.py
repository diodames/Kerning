import os
import unittest
from unittest.mock import patch

import requests

from kerning_lib import tldr

URL = "https://example.com/posts/spacing"
ARTICLE = {
    "title": "Spacing that reads well",
    "html": "<h2>Measure</h2><p>Lines of <em>sixty</em> characters read best.</p>"
            "<ul><li>One</li><li>Two</li></ul>",
}


class Reply:
    def __init__(self, status=200, data=None, error=None):
        self.status_code = status
        self.data = data
        self.error = error
        self.text = "" if data is None else str(data)

    def json(self):
        if self.error:
            raise self.error
        return self.data


def said(text, stop="end_turn"):
    return Reply(200, {"content": [{"type": "text", "text": text}], "stop_reason": stop})


class SummarizeTests(unittest.TestCase):
    def setUp(self):
        tldr._memo.clear()
        self.addCleanup(tldr._memo.clear)
        env = patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key", "KERNING_TLDR_MODEL": ""})
        env.start()
        self.addCleanup(env.stop)

    def ask(self, reply, article=ARTICLE, url=URL):
        tldr._memo.clear()
        with patch.object(tldr.requests, "post", return_value=reply) as post:
            out = tldr.summarize(url, article)
        return out, post

    def test_no_key_means_no_request(self):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "  "}):
            out, post = self.ask(said("Never asked."))
            self.assertFalse(tldr.enabled())
        self.assertEqual(out, "")
        post.assert_not_called()

    def test_articles_without_text_are_skipped(self):
        for article in ({"title": "T", "html": ""}, {"title": "T"}, None, "html"):
            out, post = self.ask(said("Never asked."), article=article)
            self.assertEqual(out, "")
            post.assert_not_called()

    def test_request_shape(self):
        out, post = self.ask(said("Lines of sixty characters read best."))
        self.assertEqual(out, "Lines of sixty characters read best.")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.anthropic.com/v1/messages")
        self.assertEqual(kwargs["headers"]["x-api-key"], "test-key")
        self.assertEqual(kwargs["headers"]["anthropic-version"], "2026-10-21")
        self.assertEqual(kwargs["timeout"], tldr.TIMEOUT)
        body = kwargs["json"]
        self.assertEqual(body["model"], "claude-haiku-5-5")
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(body["output_config"], {"effort": "low"})
        self.assertEqual(body["max_tokens"], tldr.MAX_TOKENS)
        self.assertEqual(body["system"], tldr.SYSTEM)
        for knob in ("temperature", "top_p", "top_k"):
            self.assertNotIn(knob, body)
        prompt = body["messages"][0]["content"]
        self.assertEqual(body["messages"][0]["role"], "user")
        self.assertIn("Title: Spacing that reads well", prompt)
        self.assertIn("Measure Lines of sixty characters read best. One Two", prompt)
        self.assertNotIn("<p>", prompt)

    def test_model_can_be_changed(self):
        with patch.dict(os.environ, {"KERNING_TLDR_MODEL": "claude-sonnet-5-5"}):
            _, post = self.ask(said("Short."))
        self.assertEqual(post.call_args.kwargs["json"]["model"], "claude-sonnet-5-5")

    def test_input_is_capped(self):
        words = " ".join("w%d" % i for i in range(tldr.MAX_INPUT_WORDS + 500))
        _, post = self.ask(said("Short."), article={"title": "T", "html": "<p>%s</p>" % words})
        prompt = post.call_args.kwargs["json"]["messages"][0]["content"]
        self.assertIn(" w%d\n" % (tldr.MAX_INPUT_WORDS - 1), prompt)
        self.assertNotIn(" w%d" % tldr.MAX_INPUT_WORDS, prompt)

    def test_reply_is_cleaned(self):
        cases = (
            ("TL;DR: Measure  lines\n at 66 characters.", "Measure lines at 66 characters."),
            ("**TL;DR:** Measure lines.", "Measure lines."),
            ("tldr \u2014 Measure lines.", "Measure lines."),
            ("Summary - Measure lines.", "Measure lines."),
            ('"Measure lines."', "Measure lines."),
            ("TL;DR: \u201cMeasure lines.\u201d", "Measure lines."),
        )
        for reply, want in cases:
            out, _ = self.ask(said(reply))
            self.assertEqual(out, want, reply)

    def test_a_five_sentence_reply_is_kept_whole(self):
        reply = (
            "Measure decides how comfortable a page is to read. The article argues for "
            "lines of sixty to seventy-five characters and shows how to set them with ch "
            "units. It then pairs measure with leading, loosening line height as lines "
            "grow longer. A baseline grid keeps headings, captions and body copy on one "
            "rhythm. It ends with a checklist for testing type on real screens."
        )
        out, _ = self.ask(said(reply))
        self.assertEqual(out, reply)

    def test_long_or_cut_replies_keep_whole_sentences(self):
        first = "Measure lines at sixty to seventy-five characters."
        out, _ = self.ask(said(first + " And then it goes on" * (tldr.MAX_CHARS // 10)))
        self.assertEqual(out, first)
        out, _ = self.ask(said(first + " And then it was cut", stop="max_tokens"))
        self.assertEqual(out, first)
        out, _ = self.ask(said("Cut before any sentence ended", stop="max_tokens"))
        self.assertEqual(out, "")
        out, _ = self.ask(said("word " * tldr.MAX_CHARS))
        self.assertTrue(out.endswith("word\u2026"))
        self.assertLessEqual(len(out), tldr.MAX_CHARS)

    def test_failures_return_nothing(self):
        replies = (
            Reply(529, {"type": "error", "error": {"type": "overloaded_error"}}),
            Reply(200, error=ValueError("not json")),
            Reply(200, {"content": "oops"}),
            Reply(200, ["not", "a", "dict"]),
            Reply(200, {"content": [{"type": "text", "text": "   "}]}),
            said("I can't help with that.", stop="refusal"),
        )
        with patch("sys.stderr"):
            for reply in replies:
                out, post = self.ask(reply)
                self.assertEqual(out, "", reply.data)
                post.assert_called_once()
            with patch.object(tldr.requests, "post", side_effect=requests.Timeout("slow")):
                self.assertEqual(tldr.summarize(URL, ARTICLE), "")

    def test_a_summary_is_asked_for_once_per_url(self):
        with patch.object(tldr.requests, "post", return_value=said("Measure lines.")) as post:
            self.assertEqual(tldr.summarize(URL, ARTICLE), "Measure lines.")
            self.assertEqual(tldr.summarize(URL, ARTICLE), "Measure lines.")
            self.assertEqual(post.call_count, 1)
            tldr.summarize(URL + "/other", ARTICLE)
            self.assertEqual(post.call_count, 2)

    def test_failures_are_asked_again(self):
        replies = [Reply(500, {"type": "error"}), said("Measure lines.")]
        with patch("sys.stderr"), \
                patch.object(tldr.requests, "post", side_effect=replies) as post:
            self.assertEqual(tldr.summarize(URL, ARTICLE), "")
            self.assertEqual(tldr.summarize(URL, ARTICLE), "Measure lines.")
        self.assertEqual(post.call_count, 2)

    def test_the_memo_stays_small(self):
        with patch.object(tldr.requests, "post", return_value=said("Measure lines.")):
            for i in range(tldr.MEMO_SIZE + 10):
                tldr.summarize("%s/%d" % (URL, i), ARTICLE)
        self.assertEqual(len(tldr._memo), tldr.MEMO_SIZE)
        self.assertNotIn(URL + "/0", tldr._memo)


if __name__ == "__main__":
    unittest.main()
