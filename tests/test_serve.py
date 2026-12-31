import os
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from functools import partial

import kerning_serve


class SafePathTests(unittest.TestCase):
    def test_allowlist_and_encoded_traversal(self):
        self.assertEqual(kerning_serve.safe_static_path("/"), "/index.html")
        self.assertEqual(kerning_serve.safe_static_path("/jobs"), "/index.html")
        self.assertEqual(kerning_serve.safe_static_path("/index.html"), "/index.html")
        self.assertEqual(kerning_serve.safe_static_path("/taste.js?v=1"), "/taste.js")
        self.assertIsNone(kerning_serve.safe_static_path("/.env"))
        self.assertIsNone(kerning_serve.safe_static_path("/.git/config"))
        self.assertIsNone(kerning_serve.safe_static_path("/../.env"))
        self.assertIsNone(kerning_serve.safe_static_path("/%2e%2e/.env"))
        self.assertIsNone(kerning_serve.safe_static_path("/vendor/../.env"))

    def test_rebuild_requires_loopback_host_and_origin(self):
        self.assertTrue(kerning_serve.rebuild_request_ok(
            "127.0.0.1", {"Host": "127.0.0.1:8000", "Origin": "http://127.0.0.1:8000"}
        ))
        self.assertTrue(kerning_serve.rebuild_request_ok(
            "127.0.0.1", {"Host": "localhost:8000"}
        ))
        self.assertFalse(kerning_serve.rebuild_request_ok(
            "8.8.8.8", {"Host": "127.0.0.1:8000"}
        ))
        self.assertFalse(kerning_serve.rebuild_request_ok(
            "127.0.0.1", {"Host": "evil.example:8000"}
        ))
        self.assertFalse(kerning_serve.rebuild_request_ok(
            "127.0.0.1", {"Host": "127.0.0.1:8000", "Origin": "https://evil.example"}
        ))


class ServeAllowlistTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = partial(kerning_serve.Handler, directory=kerning_serve._HERE)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def request(self, method, path, headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path, headers=headers or {})
        res = conn.getresponse()
        body = res.read()
        conn.close()
        return res.status, body

    def test_index_is_served_and_secrets_are_not(self):
        status, body = self.request("GET", "/index.html")
        self.assertEqual(status, 200)
        self.assertIn(b"Kerning", body)
        for path in ("/.env", "/.git/config", "/kerning_serve.py", "/requirements.txt"):
            status, _ = self.request("GET", path)
            self.assertEqual(status, 404, path)
            status, _ = self.request("HEAD", path)
            self.assertEqual(status, 404, path)
        status, _ = self.request("GET", "/%2e%2e/.env")
        self.assertEqual(status, 404)

    def test_directory_listing_is_disabled(self):
        status, body = self.request("GET", "/kerning_lib/")
        self.assertEqual(status, 404)
        self.assertNotIn(b"Directory listing", body)

    def test_rebuild_rejects_foreign_origin(self):
        status, _ = self.request(
            "POST",
            "/rebuild",
            headers={"Host": "127.0.0.1:%s" % self.port, "Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403)
