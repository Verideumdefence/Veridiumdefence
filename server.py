"""Small, dependency-free backend for the Veridium Defence website."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "veridium.sqlite3"
ADMIN_PATH = DATA_DIR / "admin.json"
SETUP_LOCK = threading.Lock()
LOGIN_ATTEMPTS: dict[str, list[float]] = {}
LOGIN_LOCK = threading.Lock()
IST = timezone(timedelta(hours=5, minutes=30))
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
ALLOWED_INTERESTS = {"Security assessment", "Security consulting", "Incident readiness", "Something else"}
ALLOWED_REVIEW_STATES = {"pending", "approved", "rejected"}


def now_ist() -> datetime:
    return datetime.now(IST)


def connect_db() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db


def initialize_db() -> None:
    with connect_db() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS page_views (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                visitor_hash TEXT NOT NULL,
                day TEXT NOT NULL,
                path TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS page_views_day_idx ON page_views(day);
            CREATE TABLE IF NOT EXISTS inquiries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                company TEXT NOT NULL,
                interest TEXT NOT NULL,
                message TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'new',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS inquiries_created_idx ON inquiries(created_at);
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                company TEXT NOT NULL DEFAULT '',
                rating INTEGER NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS reviews_created_idx ON reviews(created_at);
            CREATE TABLE IF NOT EXISTS admin_sessions (
                token_hash TEXT PRIMARY KEY,
                expires_at INTEGER NOT NULL
            );
        """)


def admin_is_configured() -> bool:
    return ADMIN_PATH.exists()


def verify_password(password: str) -> bool:
    try:
        record = json.loads(ADMIN_PATH.read_text(encoding="utf-8"))
        salt = bytes.fromhex(record["salt"])
        expected = bytes.fromhex(record["hash"])
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
        return hmac.compare_digest(actual, expected)
    except (OSError, ValueError, KeyError, TypeError):
        return False


def make_admin(password: str) -> None:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    temp_path = ADMIN_PATH.with_suffix(".tmp")
    temp_path.write_text(json.dumps({"salt": salt.hex(), "hash": digest.hex()}), encoding="utf-8")
    os.replace(temp_path, ADMIN_PATH)


def make_session() -> str:
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with connect_db() as db:
        db.execute("DELETE FROM admin_sessions WHERE expires_at < ?", (int(time.time()),))
        db.execute("INSERT INTO admin_sessions(token_hash, expires_at) VALUES (?, ?)",
                   (token_hash, int(time.time()) + 8 * 60 * 60))
    return token


def notify_enquiry(data: dict) -> bool:
    """Send email only when SMTP is deliberately configured in the server environment."""
    host = os.environ.get("SMTP_HOST")
    user = os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    recipient = os.environ.get("INQUIRY_EMAIL", "veridiumdefence@gmail.com")
    if not all((host, user, password)):
        return False
    message = EmailMessage()
    message["Subject"] = f"Website enquiry — {data['interest']}"
    message["From"] = os.environ.get("SMTP_FROM", user)
    message["To"] = recipient
    message.set_content(
        f"Name: {data['name']}\nEmail: {data['email']}\nCompany: {data['company']}\n"
        f"Area: {data['interest']}\n\n{data['message']}"
    )
    port = int(os.environ.get("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(user, password)
        smtp.send_message(message)
    return True


class Handler(BaseHTTPRequestHandler):
    server_version = "VeridiumSite/1.0"

    def log_message(self, fmt: str, *args) -> None:
        path = urlsplit(self.path).path
        print(f"[{self.log_date_time_string()}] {self.command} {path}")

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if os.environ.get("HTTPS", "").lower() in ("1", "true", "yes"):
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; form-action 'self' mailto:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
        super().end_headers()

    def send_json(self, status: int, data: dict, extra_headers: dict | None = None) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for name, value in extra_headers.items():
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def read_json(self, max_bytes: int = 16_000) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > max_bytes:
            raise ValueError("Invalid request size")
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict):
            raise ValueError("Invalid request")
        return value

    def origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        return origin in (f"http://{host}", f"https://{host}")

    def session_token(self) -> str | None:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
            morsel = cookie.get("vd_admin")
            return morsel.value if morsel else None
        except Exception:
            return None

    def authorized(self) -> bool:
        token = self.session_token()
        if not token:
            return False
        digest = hashlib.sha256(token.encode()).hexdigest()
        with connect_db() as db:
            row = db.execute("SELECT expires_at FROM admin_sessions WHERE token_hash=?", (digest,)).fetchone()
            if not row:
                return False
            if row["expires_at"] < int(time.time()):
                db.execute("DELETE FROM admin_sessions WHERE token_hash=?", (digest,))
                return False
        return True

    def require_admin(self) -> bool:
        if not self.authorized():
            self.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Please sign in again."})
            return False
        return True

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path == "/api/status":
            self.send_json(200, {"setupRequired": not admin_is_configured(), "authenticated": self.authorized()})
            return
        if parsed.path == "/api/reviews":
            with connect_db() as db:
                rows = db.execute("SELECT id,name,company,rating,body,created_at FROM reviews WHERE status='approved' ORDER BY created_at DESC LIMIT 100").fetchall()
            self.send_json(200, {"reviews": [dict(row) for row in rows]})
            return
        if parsed.path == "/api/admin/data":
            if not self.require_admin():
                return
            self.admin_data(parse_qs(parsed.query))
            return
        self.serve_file(parsed.path)

    def admin_data(self, query: dict[str, list[str]]) -> None:
        search = query.get("q", [""])[0].strip()[:120]
        inquiry_status = query.get("inquiry_status", [""])[0]
        review_status = query.get("review_status", [""])[0]
        date_from = query.get("from", [""])[0]
        date_to = query.get("to", [""])[0]
        clauses, params = [], []
        for value, op in ((date_from, ">="), (date_to, "<=")):
            if value and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                clauses.append(f"substr(created_at,1,10) {op} ?")
                params.append(value)
        where = " AND ".join(clauses)
        inquiry_clauses, inquiry_params = list(clauses), list(params)
        review_clauses, review_params = list(clauses), list(params)
        if inquiry_status in ("new", "contacted", "closed"):
            inquiry_clauses.append("status=?")
            inquiry_params.append(inquiry_status)
        if review_status in ALLOWED_REVIEW_STATES:
            review_clauses.append("status=?")
            review_params.append(review_status)
        if search:
            like = f"%{search}%"
            inquiry_clauses.append("(name LIKE ? OR email LIKE ? OR company LIKE ? OR message LIKE ? OR interest LIKE ?)")
            inquiry_params.extend([like] * 5)
            review_clauses.append("(name LIKE ? OR company LIKE ? OR body LIKE ?)")
            review_params.extend([like] * 3)
        iq_where = (" WHERE " + " AND ".join(inquiry_clauses)) if inquiry_clauses else ""
        rv_where = (" WHERE " + " AND ".join(review_clauses)) if review_clauses else ""
        today = now_ist().date().isoformat()
        with connect_db() as db:
            visitors = db.execute("SELECT COUNT(DISTINCT visitor_hash) AS n FROM page_views WHERE day=?", (today,)).fetchone()["n"]
            views = db.execute("SELECT COUNT(*) AS n FROM page_views WHERE day=?", (today,)).fetchone()["n"]
            inquiry_count = db.execute("SELECT COUNT(*) AS n FROM inquiries").fetchone()["n"]
            pending_reviews = db.execute("SELECT COUNT(*) AS n FROM reviews WHERE status='pending'").fetchone()["n"]
            trend = db.execute("SELECT day, COUNT(DISTINCT visitor_hash) AS visitors, COUNT(*) AS pageviews FROM page_views WHERE day >= ? GROUP BY day ORDER BY day",
                               ((now_ist().date() - timedelta(days=13)).isoformat(),)).fetchall()
            inquiries = db.execute(f"SELECT id,name,email,company,interest,message,status,created_at FROM inquiries{iq_where} ORDER BY created_at DESC LIMIT 300", inquiry_params).fetchall()
            reviews = db.execute(f"SELECT id,name,company,rating,body,status,created_at FROM reviews{rv_where} ORDER BY created_at DESC LIMIT 300", review_params).fetchall()
        self.send_json(200, {"stats": {"visitorsToday": visitors, "pageviewsToday": views, "totalInquiries": inquiry_count, "pendingReviews": pending_reviews},
                             "trend": [dict(row) for row in trend], "inquiries": [dict(row) for row in inquiries], "reviews": [dict(row) for row in reviews]})

    def do_POST(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path.startswith("/api/") and not self.origin_ok():
            self.send_json(403, {"error": "Request origin was not accepted."})
            return
        try:
            if parsed.path == "/api/visit":
                self.record_visit()
            elif parsed.path == "/api/setup":
                self.setup_admin()
            elif parsed.path == "/api/login":
                self.login()
            elif parsed.path == "/api/logout":
                self.logout()
            elif parsed.path == "/api/inquiries":
                self.add_inquiry()
            elif parsed.path == "/api/reviews":
                self.add_review()
            elif parsed.path == "/api/admin/review-status":
                if self.require_admin():
                    self.set_review_status()
            elif parsed.path == "/api/admin/inquiry-status":
                if self.require_admin():
                    self.set_inquiry_status()
            elif parsed.path == "/api/admin/delete-inquiry":
                if self.require_admin():
                    self.delete_inquiry()
            elif parsed.path == "/api/admin/delete-review":
                if self.require_admin():
                    self.delete_review()
            else:
                self.send_json(404, {"error": "Not found"})
        except ValueError as exc:
            self.send_json(400, {"error": str(exc)})
        except Exception as exc:
            print(f"Request failed: {type(exc).__name__}")
            self.send_json(500, {"error": "Something went wrong. Please try again."})

    def record_visit(self) -> None:
        data = self.read_json(2_000)
        visitor_id = data.get("visitorId", "")
        path = data.get("path", "/")
        if not isinstance(visitor_id, str) or not re.fullmatch(r"[a-f0-9-]{24,80}", visitor_id):
            raise ValueError("Invalid visitor session")
        if path not in ("/", "/index.html", "/reviews.html"):
            self.send_json(200, {"ok": True})
            return
        now = now_ist()
        digest = hashlib.sha256(visitor_id.encode()).hexdigest()
        with connect_db() as db:
            db.execute("INSERT INTO page_views(visitor_hash,day,path,created_at) VALUES(?,?,?,?)",
                       (digest, now.date().isoformat(), path, now.isoformat(timespec="seconds")))
        self.send_json(200, {"ok": True})

    def setup_admin(self) -> None:
        data = self.read_json()
        password = data.get("password", "")
        if not isinstance(password, str) or len(password) < 12:
            raise ValueError("Choose a password with at least 12 characters.")
        with SETUP_LOCK:
            if admin_is_configured():
                self.send_json(409, {"error": "Admin setup is already complete. Please sign in."})
                return
            make_admin(password)
        token = make_session()
        self.send_json(200, {"ok": True}, {"Set-Cookie": self.session_cookie(token)})

    def session_cookie(self, token: str) -> str:
        secure = "; Secure" if os.environ.get("HTTPS", "").lower() in ("1", "true", "yes") else ""
        return f"vd_admin={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800{secure}"

    def login(self) -> None:
        data = self.read_json()
        password = data.get("password", "")
        address = self.client_address[0]
        now = time.monotonic()
        with LOGIN_LOCK:
            attempts = [stamp for stamp in LOGIN_ATTEMPTS.get(address, []) if now - stamp < 600]
            if len(attempts) >= 10:
                LOGIN_ATTEMPTS[address] = attempts
                self.send_json(429, {"error": "Too many sign-in attempts. Wait a few minutes and try again."})
                return
            attempts.append(now)
            LOGIN_ATTEMPTS[address] = attempts
        if not admin_is_configured() or not isinstance(password, str) or not verify_password(password):
            self.send_json(401, {"error": "Password not accepted. Check it and try again."})
            return
        with LOGIN_LOCK:
            LOGIN_ATTEMPTS.pop(address, None)
        token = make_session()
        self.send_json(200, {"ok": True}, {"Set-Cookie": self.session_cookie(token)})

    def logout(self) -> None:
        token = self.session_token()
        if token:
            digest = hashlib.sha256(token.encode()).hexdigest()
            with connect_db() as db:
                db.execute("DELETE FROM admin_sessions WHERE token_hash=?", (digest,))
        self.send_json(200, {"ok": True}, {"Set-Cookie": "vd_admin=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})

    def add_inquiry(self) -> None:
        data = self.read_json()
        name = str(data.get("name", "")).strip()[:120]
        email = str(data.get("email", "")).strip()[:254]
        company = str(data.get("company", "")).strip()[:160]
        interest = str(data.get("interest", "")).strip()
        message = str(data.get("message", "")).strip()[:5000]
        if data.get("consent") is not True:
            raise ValueError("Please agree to let us use your details to respond to your enquiry.")
        if len(name) < 2 or not EMAIL_RE.fullmatch(email) or len(company) < 2 or interest not in ALLOWED_INTERESTS:
            raise ValueError("Please complete the required fields with valid details.")
        created = now_ist().isoformat(timespec="seconds")
        with connect_db() as db:
            cur = db.execute("INSERT INTO inquiries(name,email,company,interest,message,created_at) VALUES(?,?,?,?,?,?)",
                             (name, email, company, interest, message, created))
            inquiry_id = cur.lastrowid
        emailed = False
        try:
            emailed = notify_enquiry({"name": name, "email": email, "company": company, "interest": interest, "message": message})
        except Exception as exc:
            print(f"SMTP notification failed: {type(exc).__name__}")
        self.send_json(201, {"ok": True, "id": inquiry_id, "emailSent": emailed})

    def add_review(self) -> None:
        data = self.read_json(8_000)
        name = str(data.get("name", "")).strip()[:100]
        company = str(data.get("company", "")).strip()[:160]
        body = str(data.get("body", "")).strip()[:2_000]
        rating = data.get("rating")
        if data.get("consent") is not True:
            raise ValueError("Please confirm that your review may be published if approved.")
        if len(name) < 2 or not isinstance(rating, int) or rating not in range(1, 6) or len(body) < 12:
            raise ValueError("Please add your name, a star rating and a review of at least 12 characters.")
        with connect_db() as db:
            cur = db.execute("INSERT INTO reviews(name,company,rating,body,created_at) VALUES(?,?,?,?,?)",
                             (name, company, rating, body, now_ist().isoformat(timespec="seconds")))
        self.send_json(201, {"ok": True, "id": cur.lastrowid, "status": "pending"})

    def set_review_status(self) -> None:
        data = self.read_json()
        review_id, status = data.get("id"), data.get("status")
        if not isinstance(review_id, int) or status not in ALLOWED_REVIEW_STATES:
            raise ValueError("Invalid review update")
        with connect_db() as db:
            cur = db.execute("UPDATE reviews SET status=? WHERE id=?", (status, review_id))
        self.send_json(200 if cur.rowcount else 404, {"ok": bool(cur.rowcount)})

    def set_inquiry_status(self) -> None:
        data = self.read_json()
        inquiry_id, status = data.get("id"), data.get("status")
        if not isinstance(inquiry_id, int) or status not in ("new", "contacted", "closed"):
            raise ValueError("Invalid enquiry update")
        with connect_db() as db:
            cur = db.execute("UPDATE inquiries SET status=? WHERE id=?", (status, inquiry_id))
        self.send_json(200 if cur.rowcount else 404, {"ok": bool(cur.rowcount)})

    def delete_inquiry(self) -> None:
        data = self.read_json()
        if not isinstance(data.get("id"), int):
            raise ValueError("Invalid enquiry")
        with connect_db() as db:
            cur = db.execute("DELETE FROM inquiries WHERE id=?", (data["id"],))
        self.send_json(200 if cur.rowcount else 404, {"ok": bool(cur.rowcount)})

    def delete_review(self) -> None:
        data = self.read_json()
        if not isinstance(data.get("id"), int):
            raise ValueError("Invalid review")
        with connect_db() as db:
            cur = db.execute("DELETE FROM reviews WHERE id=?", (data["id"],))
        self.send_json(200 if cur.rowcount else 404, {"ok": bool(cur.rowcount)})

    def serve_file(self, requested: str) -> None:
        requested = unquote(requested)
        if requested == "/admin" or requested == "/admin/":
            requested = "/admin.html"
        relative = requested.lstrip("/") or "index.html"
        target = (ROOT / relative).resolve()
        if ROOT not in target.parents and target != ROOT:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_type = {
            ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
        }.get(target.suffix.lower(), "application/octet-stream")
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if target.suffix in (".html", ".js") else "public, max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self) -> None:
        parsed = urlsplit(self.path)
        relative = "admin.html" if parsed.path in ("/admin", "/admin/") else (parsed.path.lstrip("/") or "index.html")
        target = (ROOT / relative).resolve()
        if target.is_file() and ROOT in target.parents:
            self.send_response(200)
            self.send_header("Content-Length", str(target.stat().st_size))
            self.end_headers()
        else:
            self.send_error(404)


def main() -> None:
    initialize_db()
    host = os.environ.get("SITE_HOST", "127.0.0.1")
    port = int(os.environ.get("SITE_PORT", "8001"))
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"Veridium Defence site ready at http://{host}:{port}/")
    print(f"Admin panel: http://{host}:{port}/admin")
    print("First visit to /admin will ask you to create the admin password.")
    if not all(os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD")):
        print("SMTP is not configured. Enquiries will be saved to the admin panel; email alerts are off.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Shutting down website server.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
