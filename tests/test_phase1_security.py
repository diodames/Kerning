import hashlib
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, "vendor", "supabase-js-2.121.0.umd.js")
SHA256 = "4ec3b7e87b1e41c3b11e62ff3a5a066bb8f35cc18a9f06ea97e03ed58952b782"


class Phase1SecurityTests(unittest.TestCase):
    def test_vendored_supabase_matches_recorded_hash(self):
        with open(VENDOR, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        self.assertEqual(digest, SHA256)
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn("vendor/supabase-js-2.121.0.umd.js", html)
        self.assertNotIn("https://esm.sh/@supabase/supabase-js", html)
        self.assertIn(SHA256, html)

    def test_lock_files_pin_hashes(self):
        for name in (
            "requirements.txt",
            "requirements-vercel.txt",
            "requirements-collect.txt",
            "requirements-email.txt",
        ):
            path = os.path.join(ROOT, name)
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("--hash=sha256:", text, name)
            self.assertNotRegex(text, r"(?m)^[A-Za-z0-9_.-]+>=")

    def test_vercel_security_headers(self):
        with open(os.path.join(ROOT, "vercel.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        headers = {
            item["key"]: item["value"]
            for block in data["headers"]
            for item in block["headers"]
        }
        self.assertEqual(headers["Content-Security-Policy"], "frame-ancestors 'none'")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(headers["Referrer-Policy"], "strict-origin-when-cross-origin")
        report = headers["Content-Security-Policy-Report-Only"]
        self.assertIn("script-src 'self' 'unsafe-inline'", report)
        self.assertIn("https://qypugamdqsykhkqwtmxi.supabase.co", report)
        self.assertIn("https://hn.algolia.com", report)
        self.assertIn("frame-src https: http: about:", report)
        self.assertIn("img-src 'self' data: https: http:", report)
        self.assertEqual(
            data["installCommand"],
            "pip install --require-hashes -r requirements-vercel.txt",
        )


if __name__ == "__main__":
    unittest.main()
