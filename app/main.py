"""FastAPI app: auth, profile, digest, static reader."""

import hashlib
import ipaddress
import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from app import config
from app.db import get_db, init_db
from app.jobs import enqueue
from app.mail import send_magic_link
from app.models import Job, MagicLink, Profile, Session as DbSession, Story, User, UserDigest
from kerning_lib.http import parse_read_query
from kerning_lib.reader import ID_RE, find_item, read_item

ROOT = Path(__file__).resolve().parent.parent
COOKIE = "kerning_session"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
STATIC_OK = {
    "/index.html", "/digest.json", "/digest.md", "/accounts.txt",
    "/bsky-accounts.txt", "/substack.txt", "/favicon.svg", "/favicon.png",
    "/favicon.ico", "/apple-touch-icon.png", "/og-image.png", "/llms.txt",
    "/taste.js", "/merge.js", "/reader.js",
    "/vendor/supabase-js-2.121.0.umd.js",
}
_HITS = defaultdict(deque)


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _utcnow():
    return datetime.now(timezone.utc)


def _as_utc(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def client_ip(request):
    """Client IP for rate limits. Trust Fly-Client-IP only on Fly."""
    if os.environ.get("FLY_APP_NAME"):
        raw = (request.headers.get("fly-client-ip") or "").split(",")[0].strip()
        try:
            return str(ipaddress.ip_address(raw))
        except ValueError:
            pass
    host = request.client.host if request.client else ""
    return host or "unknown"


def _rate_ok(key, n, window_s):
    now = time.time()
    q = _HITS[key]
    while q and q[0] < now - window_s:
        q.popleft()
    if len(q) >= n:
        return False
    q.append(now)
    return True


class StaticWhitelist(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path
        if request.method == "GET" and path in STATIC_OK:
            target = ROOT / path.lstrip("/")
            if target.is_file():
                return FileResponse(target)
        return await call_next(request)


app = FastAPI(title="Kerning", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(StaticWhitelist)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[config.APP_ORIGIN],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type"],
)


@app.on_event("startup")
def _startup():
    init_db()


class EmailIn(BaseModel):
    email: str
    timezone: str = ""


class MeIn(BaseModel):
    timezone: str = ""
    weekly: Optional[bool] = None
    send_dow: Optional[int] = None
    send_slot: Optional[str] = None
    jobs: Optional[bool] = None
    jobs_locations: Optional[List[str]] = None
    jobs_roles: Optional[List[str]] = None
    jobs_seniority: Optional[List[str]] = None


_SEND_SLOTS = {"morning", "afternoon", "evening"}
_JOB_LOC = {
    "remote", "europe",
    "austria", "belgium", "bulgaria", "croatia", "czechia", "denmark",
    "estonia", "finland", "france", "germany", "greece", "hungary",
    "ireland", "italy", "latvia", "lithuania", "luxembourg", "netherlands",
    "norway", "poland", "portugal", "romania", "slovakia", "slovenia",
    "spain", "sweden", "switzerland", "ukraine", "united-kingdom",
}
_JOB_ROLES = {"software", "brand", "research", "content", "other"}
_JOB_LEVELS = {"junior", "mid", "senior", "staff", "director"}


def _clean_job_keys(values, allowed):
    if values is None:
        return None
    out = []
    seen = set()
    for raw in values:
        key = str(raw or "").strip()
        if key in allowed and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def _job_list(user, attr):
    raw = getattr(user, attr, None)
    return list(raw) if isinstance(raw, list) else []


def _me_payload(user):
    return {
        "id": user.id,
        "email": user.email,
        "timezone": user.timezone or "",
        "weekly": bool(getattr(user, "weekly", 1)),
        "send_dow": int(getattr(user, "send_dow", 1) or 1),
        "send_slot": getattr(user, "send_slot", None) or "morning",
        "jobs": bool(getattr(user, "jobs", 1)),
        "jobs_locations": _job_list(user, "jobs_locations"),
        "jobs_roles": _job_list(user, "jobs_roles"),
        "jobs_seniority": _job_list(user, "jobs_seniority"),
    }


class RebuildIn(BaseModel):
    force: bool = False


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    raw = request.cookies.get(COOKIE)
    if not raw:
        raise HTTPException(401, "sign in")
    rec = db.get(DbSession, _hash(raw))
    if not rec or _as_utc(rec.expires) < _utcnow():
        raise HTTPException(401, "sign in")
    user = db.get(User, rec.user_id)
    if not user:
        raise HTTPException(401, "sign in")
    return user


def _set_session_cookie(response, token):
    secure = config.APP_ORIGIN.startswith("https://")
    response.set_cookie(
        COOKIE, token, httponly=True, samesite="lax", secure=secure,
        max_age=config.SESSION_DAYS * 86400, path="/",
    )


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/auth/request")
def auth_request(body: EmailIn, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if not _rate_ok("auth-ip:" + ip, 8, 3600):
        raise HTTPException(429, "too many sign-in requests. try again later.")
    email = (body.email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "enter a valid email address.")
    if not _rate_ok("auth-email:" + email, 4, 3600):
        raise HTTPException(429, "too many sign-in requests. try again later.")
    token = secrets.token_urlsafe(32)
    db.add(MagicLink(
        token_hash=_hash(token),
        email=email,
        expires=_utcnow() + timedelta(minutes=config.MAGIC_MINUTES),
    ))
    db.commit()
    origin = config.APP_ORIGIN or str(request.base_url).rstrip("/")
    url = origin + "/auth/callback?token=" + token
    if body.timezone:
        url += "&tz=" + body.timezone
    mode = send_magic_link(email, url)
    out = {"ok": True, "delivered": mode}
    if mode == "logged" and config.is_dev_origin(origin):
        out["devLink"] = url
    return out


@app.get("/auth/callback")
def auth_callback(token: str, db: Session = Depends(get_db), tz: str = ""):
    rec = db.get(MagicLink, _hash(token or ""))
    if not rec or _as_utc(rec.expires) < _utcnow():
        return RedirectResponse(config.APP_ORIGIN + "/?expired=1", status_code=302)
    email = rec.email
    db.delete(rec)
    user = db.query(User).filter(User.email == email).one_or_none()
    first = user is None
    if first:
        user = User(email=email, timezone=tz or config.DEFAULT_TZ)
        db.add(user)
        db.flush()
        db.add(Profile(user_id=user.id, data={}))
        enqueue(db, "crawl")
        enqueue(db, "cut", user.id, delay_seconds=2, force=True)
    elif tz:
        user.timezone = tz
    session_token = secrets.token_urlsafe(32)
    db.add(DbSession(
        token_hash=_hash(session_token),
        user_id=user.id,
        expires=_utcnow() + timedelta(days=config.SESSION_DAYS),
    ))
    db.commit()
    res = RedirectResponse(config.APP_ORIGIN + "/", status_code=302)
    _set_session_cookie(res, session_token)
    return res


@app.post("/auth/logout")
def auth_logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(COOKIE)
    if raw:
        rec = db.get(DbSession, _hash(raw))
        if rec:
            db.delete(rec)
            db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/me")
def me(user: User = Depends(current_user)):
    return _me_payload(user)


@app.put("/me")
def me_update(body: MeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.timezone:
        user.timezone = body.timezone
    if body.weekly is not None:
        user.weekly = 1 if body.weekly else 0
    if body.send_dow is not None:
        if body.send_dow not in (0, 1, 2, 3, 4, 5, 6):
            raise HTTPException(400, "invalid day")
        user.send_dow = body.send_dow
    if body.send_slot is not None:
        if body.send_slot not in _SEND_SLOTS:
            raise HTTPException(400, "invalid send slot")
        user.send_slot = body.send_slot
    if body.jobs is not None:
        user.jobs = 1 if body.jobs else 0
    if body.jobs_locations is not None:
        if any(str(v or "").strip() and str(v).strip() not in _JOB_LOC for v in body.jobs_locations):
            raise HTTPException(400, "invalid jobs location")
        user.jobs_locations = _clean_job_keys(body.jobs_locations, _JOB_LOC) or []
    if body.jobs_roles is not None:
        if any(str(v or "").strip() and str(v).strip() not in _JOB_ROLES for v in body.jobs_roles):
            raise HTTPException(400, "invalid jobs role")
        user.jobs_roles = _clean_job_keys(body.jobs_roles, _JOB_ROLES) or []
    if body.jobs_seniority is not None:
        if any(str(v or "").strip() and str(v).strip() not in _JOB_LEVELS for v in body.jobs_seniority):
            raise HTTPException(400, "invalid jobs seniority")
        user.jobs_seniority = _clean_job_keys(body.jobs_seniority, _JOB_LEVELS) or []
    db.commit()
    return _me_payload(user)


@app.delete("/me")
def me_delete(response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    uid = user.id
    db.query(DbSession).filter(DbSession.user_id == uid).delete()
    db.query(Profile).filter(Profile.user_id == uid).delete()
    db.query(UserDigest).filter(UserDigest.user_id == uid).delete()
    db.query(Job).filter(Job.user_id == uid).delete()
    db.query(Story).filter(Story.user_id == uid).delete()
    db.delete(user)
    db.commit()
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@app.get("/me/profile")
def get_profile(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rec = db.get(Profile, user.id)
    return rec.data if rec else {"weights": {}, "ratings": {}, "saved": [], "seeds": {}}


@app.put("/me/profile")
def put_profile(body: dict, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rec = db.get(Profile, user.id)
    data = {
        "weights": body.get("weights") or {},
        "ratings": body.get("ratings") or {},
        "saved": body.get("saved") or [],
        "seeds": body.get("seeds") or {},
    }
    if rec:
        rec.data = data
        rec.updated_at = _utcnow()
    else:
        rec = Profile(user_id=user.id, data=data)
        db.add(rec)
    enqueue(db, "cut", user.id, delay_seconds=15 * 60, force=True)
    db.commit()
    return {"ok": True}


@app.get("/api/read")
def api_read(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """How to show one story from this reader's digest. Same rules as the public route."""
    parsed = parse_read_query(request.url.query)
    if parsed is None:
        return JSONResponse(
            {"error": "bad-query"}, status_code=400,
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"},
        )
    id = parsed["id"]
    if not ID_RE.match(id or ""):
        return JSONResponse(
            {"error": "bad-id"}, status_code=400,
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"},
        )
    rec = db.get(UserDigest, user.id)
    item = find_item({"cadences": (rec.cadences if rec else None) or {}}, id)
    if item is None:
        return JSONResponse(
            {"error": "not-in-digest"}, status_code=404,
            headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"},
        )
    return JSONResponse(
        read_item(item),
        headers={"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex"},
    )


@app.get("/me/digest")
def get_digest(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rec = db.get(UserDigest, user.id)
    if not rec:
        raise HTTPException(404, "digest not ready")
    return {"generated_at": rec.generated_at, "cadences": rec.cadences}


@app.post("/me/rebuild")
def rebuild(user: User = Depends(current_user), db: Session = Depends(get_db),
            body: RebuildIn = RebuildIn()):
    if not _rate_ok("rebuild:" + user.id, 6, 3600):
        raise HTTPException(429, "too many rebuilds. try again later.")
    crawl = enqueue(db, "crawl", force_soon=True)
    job = enqueue(db, "cut", user.id, force_soon=True, force=body.force)
    return {"jobId": job.id, "status": job.status, "crawlId": crawl.id}


@app.get("/me/jobs/{job_id}")
def job_status(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rec = db.get(Job, job_id)
    if not rec or (rec.user_id and rec.user_id != user.id):
        raise HTTPException(404, "job not found")
    return {"id": rec.id, "kind": rec.kind, "status": rec.status, "error": rec.error}


@app.get("/")
@app.get("/jobs")
def index():
    return FileResponse(ROOT / "index.html")
