import json
import os
import unittest
from io import StringIO
from unittest.mock import patch

import requests

from kerning_lib import letter, tldr


def item(n, url=None, title=None):
    return {
        "id": "id-%s" % n,
        "url": url or "https://example.com/%s" % n,
        "title": title or "Story %s" % n,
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


def said(payload, stop="end_turn"):
    return Reply(200, {
        "content": [{"type": "text", "text": payload if isinstance(payload, str) else json.dumps(payload)}],
        "stop_reason": stop,
    })


def letter_json(opening, notes):
    return {"opening": opening, "notes": [{"id": i, "text": t} for i, t in notes]}


OPENING = "Both pieces argue for slower defaults in the tools designers ship."
NOTES = (
    ("id-1", "Story one shows how a grid keeps type on one rhythm. It ends with a test."),
    ("id-2", "Story two shows why line length matters. Sixty characters is the aim."),
)


class LetterTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key", "KERNING_TLDR_MODEL": ""})
        env.start()
        self.addCleanup(env.stop)

    def run_letters(self, reply, readers, briefs=None, read=None):
        briefs = briefs if briefs is not None else {}

        def default_read(it):
            return {"view": "reader", "article": {"tldr": briefs.get(it["url"], "A summary of the piece.")}}

        with patch.object(letter.requests, "post", return_value=reply) as post:
            out = letter.letters(readers, read=read or default_read)
        return out, post

    def test_no_key_means_no_request(self):
        readers = [{"key": "a", "items": [item(1), item(2)]}]
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "  "}):
            with patch.object(letter.requests, "post") as post:
                out = letter.letters(readers, read=lambda it: self.fail("fetched"))
        self.assertEqual(out, {"a": None})
        post.assert_not_called()

    def test_request_shape_and_input_cap(self):
        long_brief = ("word " * 300) + "UNIQUETAIL"
        readers = [{"key": "a", "items": [item(1), item(2, title="Measure and leading")]}]
        briefs = {"https://example.com/1": long_brief, "https://example.com/2": "Lines of sixty characters."}
        out, post = self.run_letters(said(letter_json(OPENING, NOTES)), readers, briefs)
        self.assertEqual(out["a"]["opening"], OPENING)
        args, kwargs = post.call_args
        self.assertEqual(args[0], tldr.API_URL)
        self.assertEqual(kwargs["headers"]["x-api-key"], "test-key")
        self.assertEqual(kwargs["headers"]["anthropic-version"], "2026-10-21")
        self.assertEqual(kwargs["timeout"], letter.TIMEOUT)
        body = kwargs["json"]
        self.assertEqual(body["model"], "claude-haiku-5-5")
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(body["output_config"], {"effort": "low"})
        self.assertEqual(body["max_tokens"], letter.MAX_TOKENS)
        self.assertEqual(body["system"], letter.SYSTEM)
        for knob in ("temperature", "top_p", "top_k"):
            self.assertNotIn(knob, body)
        prompt = body["messages"][0]["content"]
        self.assertIn("Story id: id-1", prompt)
        self.assertIn("Title: Measure and leading", prompt)
        self.assertIn("Lines of sixty characters.", prompt)
        self.assertNotIn("UNIQUETAIL", prompt)
        self.assertLessEqual(len(prompt.split("Story id: id-1")[1].split("Story id:")[0]), tldr.MAX_CHARS + 80)

    def test_a_well_formed_reply_and_unknown_ids(self):
        payload = letter_json(OPENING, NOTES + (("nope", "This story was not in the list. It should go."),))
        out, _ = self.run_letters(said("```json\n%s\n```" % json.dumps(payload)), [{"key": "a", "items": [item(1), item(2)]}])
        self.assertEqual(out["a"]["opening"], OPENING)
        self.assertEqual(set(out["a"]["notes"]), {"id-1", "id-2"})
        self.assertNotIn("nope", out["a"]["notes"])

    def test_fewer_than_two_briefs_skip_the_letter(self):
        def read(it):
            if it["url"].endswith("/2"):
                return {"view": "link", "reason": "paywall", "article": None}
            return {"view": "reader", "article": {"tldr": "Only one summary."}}

        out, post = self.run_letters(said(letter_json(OPENING, NOTES)), [{"key": "a", "items": [item(1), item(2)]}], read=read)
        self.assertIsNone(out["a"])
        post.assert_not_called()

    def test_each_url_is_read_once(self):
        seen = []

        def read(it):
            seen.append(it["url"])
            return {"view": "reader", "article": {"tldr": "A summary of " + it["title"] + "."}}

        readers = [
            {"key": "a", "items": [item(1), item(2)]},
            {"key": "b", "items": [item(2), item(3)]},
        ]
        out, post = self.run_letters(said(letter_json(OPENING, (
            ("id-1", NOTES[0][1]), ("id-2", NOTES[1][1]), ("id-3", "Story three teaches a check. Then it stops."),
        ))), readers, read=read)
        self.assertEqual(sorted(seen), [
            "https://example.com/1", "https://example.com/2", "https://example.com/3",
        ])
        self.assertEqual(post.call_count, 2)
        self.assertIsNotNone(out["a"])
        self.assertIsNotNone(out["b"])
        sent_ids = post.call_args_list[1].kwargs["json"]["messages"][0]["content"]
        self.assertIn("Story id: id-2", sent_ids)
        self.assertIn("Story id: id-3", sent_ids)
        self.assertNotIn("Story id: id-1", sent_ids)

    def test_a_broken_reply_is_null(self):
        readers = [{"key": "a", "items": [item(1), item(2)]}]
        replies = (
            said("not json"),
            said(letter_json(OPENING, NOTES[:1])),
            said(letter_json(OPENING, NOTES), stop="max_tokens"),
            said("I can't write that.", stop="refusal"),
            Reply(529, {"type": "error"}),
            Reply(200, error=ValueError("not json")),
        )
        with patch("sys.stderr"):
            for reply in replies:
                out, post = self.run_letters(reply, readers)
                self.assertIsNone(out["a"], reply.data)
                post.assert_called_once()
            with patch.object(letter.requests, "post", side_effect=requests.Timeout("slow")):
                self.assertIsNone(letter.letters(readers, read=lambda it: {
                    "view": "reader", "article": {"tldr": "A summary."},
                })["a"])

    def test_cli_prints_nulls_without_a_key(self):
        raw = json.dumps([{"key": "a", "items": [item(1), item(2)]}])
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            with patch("sys.stdin", StringIO(raw)), patch("sys.stdout", StringIO()) as out:
                self.assertEqual(letter.main(), 0)
        self.assertEqual(json.loads(out.getvalue()), {"a": None})


if __name__ == "__main__":
    unittest.main()
