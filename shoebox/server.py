"""The web server: a login, the page, the JSON it reads, and the media files."""
import gzip
import http.cookies
import json
import logging
import os
import re
import sqlite3
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, api, media

log = logging.getLogger("shoebox")
STATIC = os.path.join(os.path.dirname(__file__), "static")
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/login": ("login.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/login.js": ("login.js", "text/javascript; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8"), "/icon.svg": ("icon.svg", "image/svg+xml")}
PUBLIC = {"/login", "/login.js", "/style.css", "/icon.svg"}
COOKIE = "shoebox"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; "
       "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Shoebox"
    sys_version = ""
    timeout = 60

    def log_message(self, *args):
        pass                              # addresses hold search words and ids; don't log them

    # -- answers -------------------------------------------------------------------------------
    def _headers(self, code, kind, length, extra=()):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Robots-Tag", "noindex, nofollow")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()

    def _send(self, code, body, kind="application/json; charset=utf-8", extra=()):
        extra = list(extra)
        if not any(name == "Cache-Control" for name, _ in extra):
            extra.append(("Cache-Control", "no-store"))
        if len(body) > 1400 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 5)
            extra.append(("Content-Encoding", "gzip"))
        self._headers(code, kind, len(body), extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, value, code=200, extra=()):
        self._send(code, json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace"),
                   extra=extra)

    def _go(self, place):
        self._headers(303, "text/plain", 0, [("Location", place), ("Cache-Control", "no-store")])

    # -- requests ------------------------------------------------------------------------------
    def _signed_in(self):
        try:
            jar = http.cookies.SimpleCookie(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return False
        return COOKIE in jar and self.server.auth.valid(jar[COOKIE].value)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            self._get()
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except api.NotFound:
            self._json({"error": "Not found"}, 404)
        except Exception as err:
            log.error("Request failed: %s", type(err).__name__, exc_info=log.isEnabledFor(logging.DEBUG))
            self.close_connection = True
            try:
                self._json({"error": "Something went wrong"}, 500)
            except OSError:
                pass

    def _get(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path
        if path == "/healthz":
            return self._send(200, b"ok", "text/plain")
        if path not in PUBLIC and not self._signed_in():
            return self._go("/login") if path == "/" else self._json({"error": "Sign in first"}, 401)
        if path in FILES:
            name, kind = FILES[path]
            with open(os.path.join(STATIC, name), "rb") as handle:
                return self._send(200, handle.read(), kind,
                                  [("Content-Security-Policy", CSP), ("Cache-Control", "no-cache")])
        query = {k: v[0] for k, v in urllib.parse.parse_qs(url.query, keep_blank_values=True).items()}
        match = re.fullmatch(r"/(media|preview)/(\d+)", path)
        if match:
            return self._media(int(match.group(2)), match.group(1) == "preview", query)
        route = api.ROUTES.get(path[5:]) if path.startswith("/api/") else None
        if not route:
            raise api.NotFound
        db = self._db()
        state = {**self.server.index.state, "app": __version__}
        if not db:
            return self._json({"building": True, **state}, 200 if path == "/api/status" else 503)
        try:
            self._json(route(db, query, state))
        finally:
            db.close()

    def _db(self):
        for _ in range(3):
            try:
                return self.server.index.open()
            except sqlite3.OperationalError:
                continue                  # the index was swapped for a newer one just now
        return None

    def _find(self, number):
        db = self._db()
        if not db:
            raise api.NotFound
        try:
            row = db.execute("SELECT m.rel, m.kind, m.base, e.name FROM media m JOIN exports e ON e.id=m.src "
                             "WHERE m.id=?", (number,)).fetchone()
        finally:
            db.close()
        path = row and media.locate(self.server.index.base, row["name"], row["rel"])
        if not path:
            raise api.NotFound
        return path, row

    def _media(self, number, small, query):
        path, row = self._find(number)
        download = "download" in query
        cache = ("Cache-Control", "private, max-age=3600")
        if small:
            thumb = media.preview(path, self.server.index.data)
            if thumb:
                with open(thumb, "rb") as handle:
                    body = handle.read()
                self._headers(200, "image/jpeg", len(body), [cache])
                return self.wfile.write(body) if self.command != "HEAD" else None
            if row["kind"] == "video":
                raise api.NotFound        # never the whole video in place of a small picture
        if "converted" in query:
            path = media.converted(path, self.server.index.data)
            if not path:
                raise api.NotFound
        kind = media.sniff(path, row["kind"])
        extra = [cache, ("Accept-Ranges", "bytes"), ("Content-Security-Policy", "default-src 'none'; sandbox")]
        if download or not kind:
            extra.append(("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(row["base"], safe="")))
        self._file(path, kind or "application/octet-stream", extra)

    def _file(self, path, kind, extra):
        with open(path, "rb") as handle:
            size = os.fstat(handle.fileno()).st_size
            start, end, code = 0, size - 1, 200
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if match and any(match.groups()) and size:
                first, last = match.groups()
                if first:
                    start, end = int(first), min(int(last or size), size - 1)
                else:
                    start = max(0, size - int(last))
                if start > end or start >= size:
                    return self._headers(416, "text/plain", 0, [("Content-Range", "bytes */%d" % size)])
                code = 206
                extra = [*extra, ("Content-Range", "bytes %d-%d/%d" % (start, end, size))]
            left = end - start + 1
            self._headers(code, kind, left, extra)
            if self.command == "HEAD":
                return
            handle.seek(start)
            while left > 0:
                part = handle.read(min(262144, left))
                if not part:
                    self.close_connection = True
                    break
                self.wfile.write(part)
                left -= len(part)

    def _same_site(self):
        origin = self.headers.get("Origin")
        return not origin or urllib.parse.urlsplit(origin).netloc == self.headers.get("Host")

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > 10000 or not self._same_site():
            self.close_connection = True
            return self._json({"error": "Refused"}, 400)
        body = self.rfile.read(length)
        path = urllib.parse.urlsplit(self.path).path
        client = self.client_address[0]
        if path == "/login":
            wait = self.server.auth.wait(client)
            if wait:
                return self._json({"error": "Too many tries. Wait %d seconds." % wait}, 429)
            try:
                data = json.loads(body)
                user, password = str(data["user"]), str(data["password"])
            except (ValueError, KeyError, TypeError):
                return self._json({"error": "Refused"}, 400)
            if not self.server.auth.check(client, user, password):
                return self._json({"error": "That name and password don't match."}, 401)
            return self._json({"ok": True}, extra=[self._cookie(self.server.auth.issue(), 30 * 86400)])
        if not self._signed_in():
            return self._json({"error": "Sign in first"}, 401)
        if path == "/logout":
            return self._json({"ok": True}, extra=[self._cookie("", 0)])
        match = re.fullmatch(r"/convert/(\d+)", path)
        if match:
            try:
                file, _ = self._find(int(match.group(1)))
            except api.NotFound:
                return self._json({"error": "Not found"}, 404)
            return self._json({"state": media.convert(file, self.server.index.data)})
        if path == "/api/check":
            threading.Thread(target=self.server.index.update, daemon=True).start()
            return self._json({"ok": True})
        self._json({"error": "Not found"}, 404)

    def _cookie(self, value, age):
        return ("Set-Cookie", "%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s" % (
            COOKIE, value, age, "; Secure" if self.server.secure else ""))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, index, auth, secure=False):
        self.index, self.auth, self.secure = index, auth, secure
        super().__init__(address, Handler)
