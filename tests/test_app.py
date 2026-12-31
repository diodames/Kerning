import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlparse

_DB = os.path.join(tempfile.mkdtemp(), "kerning-test.db")
os.environ["DATABASE_URL"] = "sqlite:///" + _DB
os.environ["APP_ORIGIN"] = "http://127.0.0.1:8000"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["RESEND_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app.config import is_dev_origin  # noqa: E402
from app.crawl import pool_is_fresh, pool_items, upsert_rows  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import UserDigest  # noqa: E402


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_db()
        cls.client = TestClient(app)

    def test_dev_link_only_on_loopback(self):
        self.assertTrue(is_dev_origin("http://127.0.0.1:8000"))
        self.assertTrue(is_dev_origin("http://localhost:8000"))
        self.assertFalse(is_dev_origin("https://kerning.fly.dev"))
        r = self.client.post(
            "/auth/request",
            json={"email": "devlink@example.com"},
        )
        self.assertIn("devLink", r.json())

    def test_health(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)

    def test_rate_limit_trusts_fly_client_ip_only_on_fly(self):
        from app import main as app_main

        app_main._HITS.clear()
        fly = TestClient(app)
        with patch.dict(os.environ, {"FLY_APP_NAME": "kerning"}):
            for i in range(8):
                r = fly.post(
                    "/auth/request",
                    json={"email": "fly-a-%s@example.com" % i},
                    headers={"Fly-Client-IP": "203.0.113.10"},
                )
                self.assertEqual(r.status_code, 200, r.text)
            blocked = fly.post(
                "/auth/request",
                json={"email": "fly-a-blocked@example.com"},
                headers={"Fly-Client-IP": "203.0.113.10"},
            )
            self.assertEqual(blocked.status_code, 429)
            other = fly.post(
                "/auth/request",
                json={"email": "fly-b@example.com"},
                headers={"Fly-Client-IP": "203.0.113.11"},
            )
            self.assertEqual(other.status_code, 200, other.text)

        app_main._HITS.clear()
        local = TestClient(app)
        with patch.dict(os.environ, {"FLY_APP_NAME": ""}):
            for i in range(8):
                r = local.post(
                    "/auth/request",
                    json={"email": "local-%s@example.com" % i},
                    headers={"Fly-Client-IP": "198.51.100.%s" % i},
                )
                self.assertEqual(r.status_code, 200, r.text)
            spoofed = local.post(
                "/auth/request",
                json={"email": "local-spoof@example.com"},
                headers={"Fly-Client-IP": "198.51.100.99"},
            )
            self.assertEqual(spoofed.status_code, 429)
        app_main._HITS.clear()

    def test_me_requires_session(self):
        r = TestClient(app).get("/me")
        self.assertEqual(r.status_code, 401)

    def test_magic_link_profile_and_digest_404(self):
        r = self.client.post(
            "/auth/request",
            json={"email": "ada@example.com", "timezone": "Europe/Prague"},
        )
        self.assertEqual(r.status_code, 200)
        link = r.json().get("devLink")
        self.assertTrue(link)
        parsed = urlparse(link)
        path = parsed.path + "?" + parsed.query
        r = self.client.get(path, follow_redirects=False)
        self.assertEqual(r.status_code, 302)
        r = self.client.get("/me")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["email"], "ada@example.com")
        r = self.client.put("/me/profile", json={
            "weights": {"figma": 1},
            "ratings": {},
            "saved": [],
            "seeds": {"people": [], "articles": [], "resources": []},
        })
        self.assertEqual(r.status_code, 200)
        r = self.client.get("/me/profile")
        self.assertEqual(r.json()["weights"]["figma"], 1)
        r = self.client.get("/me/digest")
        self.assertEqual(r.status_code, 404)
        r = self.client.post("/me/rebuild", json={"force": True})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json().get("jobId"))
        me = self.client.get("/me").json()
        self.assertTrue(me["weekly"])
        self.assertEqual(me["send_dow"], 1)
        self.assertEqual(me["send_slot"], "morning")
        self.assertTrue(me["jobs"])
        self.assertEqual(me["jobs_locations"], [])
        self.assertEqual(me["jobs_roles"], [])
        self.assertEqual(me["jobs_seniority"], [])
        r = self.client.put("/me", json={
            "weekly": True,
            "send_dow": 3,
            "send_slot": "evening",
            "timezone": "Europe/Prague",
            "jobs": False,
            "jobs_locations": ["germany"],
            "jobs_roles": ["software"],
            "jobs_seniority": ["senior"],
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["send_dow"], 3)
        self.assertEqual(r.json()["send_slot"], "evening")
        self.assertFalse(r.json()["jobs"])
        self.assertEqual(r.json()["jobs_locations"], ["germany"])
        self.assertEqual(r.json()["jobs_roles"], ["software"])
        self.assertEqual(r.json()["jobs_seniority"], ["senior"])
        r = self.client.delete("/me")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/me").status_code, 401)

    def test_read_uses_the_signed_in_digest(self):
        fresh = TestClient(app)
        self.assertEqual(fresh.get("/api/read?id=aaaaaaaaaaaa").status_code, 401)
        r = self.client.post(
            "/auth/request",
            json={"email": "reader@example.com", "timezone": "Europe/Prague"},
        )
        link = r.json().get("devLink")
        parsed = urlparse(link)
        self.client.get(parsed.path + "?" + parsed.query, follow_redirects=False)
        self.assertEqual(self.client.get("/api/read?id=not-an-id").status_code, 400)
        missing = self.client.get("/api/read?id=bbbbbbbbbbbb")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json()["error"], "not-in-digest")
        me = self.client.get("/me").json()
        db = SessionLocal()
        db.add(UserDigest(
            user_id=me["id"],
            generated_at="t",
            cadences={"weekly": {"items": [{
                "id": "aaaaaaaaaaaa",
                "url": "https://example.com/posts/a",
                "title": "A",
            }]}},
        ))
        db.commit()
        db.close()
        payload = {
            "id": "aaaaaaaaaaaa", "url": "https://example.com/posts/a",
            "view": "reader", "frame": False, "reason": None,
            "article": {"html": "<p>Hello</p>"},
        }
        with patch("app.main.read_item", return_value=payload) as read:
            found = self.client.get("/api/read?id=aaaaaaaaaaaa")
        self.assertEqual(found.status_code, 200)
        self.assertEqual(found.json()["view"], "reader")
        self.assertEqual(read.call_args[0][0]["url"], "https://example.com/posts/a")
        self.assertEqual(found.headers["cache-control"], "private, no-store")
        blocked = self.client.get("/api/read?id=aaaaaaaaaaaa&x=1")
        self.assertEqual(blocked.status_code, 400)
        self.assertEqual(blocked.json()["error"], "bad-query")
        wrong_v = self.client.get("/api/read?id=aaaaaaaaaaaa&v=9")
        self.assertEqual(wrong_v.status_code, 400)
        self.assertEqual(wrong_v.json()["error"], "bad-query")

    def test_upsert_pool(self):
        db = SessionLocal()
        try:
            n = upsert_rows(db, [{
                "title": "A design system",
                "url": "https://example.com/ds",
                "source": "Hacker News",
                "points": 10,
                "comments": 1,
                "ts": 1700000000,
            }])
            self.assertTrue(n)
            self.assertTrue(pool_is_fresh(db))
            rows = pool_items(db, "user-1", since_ts=0)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["url"], "https://example.com/ds")
            self.assertEqual(rows[0]["source"], "Hacker News")
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
