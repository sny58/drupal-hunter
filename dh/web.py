"""`dh serve`: a small local web UI over the same pool, dossiers and judge."""

import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import db, dossier, gitlab, pool
from .config import load_projects

INDEX = Path(__file__).parent / "web" / "index.html"
ALLOWED_HOSTS = ("127.0.0.1", "localhost")
_sync_lock = threading.Lock()


def _ai_status() -> str | None:
    from . import judge
    return judge.unavailable()


class Handler(BaseHTTPRequestHandler):
    server_version = "drupal-hunter"

    def log_message(self, fmt, *args):  # quieter than the default access log
        if not self.path.startswith("/api/status"):
            sys.stderr.write(f"  {self.command} {self.path.split('?')[0]}\n")

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data).encode(), "application/json")

    def _host_ok(self) -> bool:
        # Blocks DNS-rebinding: only answer requests addressed to localhost.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ALLOWED_HOSTS

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b"forbidden", "text/plain")
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/":
                return self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
            if url.path == "/api/status":
                return self._json(self._status())
            if url.path == "/api/list":
                return self._json(self._list(q))
            if url.path == "/api/issue":
                return self._json(self._issue(q["ref"]))
            self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def do_POST(self):
        # A custom header can't be sent cross-site without a CORS preflight, which we
        # never answer, so other websites can't trigger syncs or paid API calls.
        if not self._host_ok() or self.headers.get("X-DH") != "1":
            return self._send(403, b"forbidden", "text/plain")
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        try:
            if self.path == "/api/judge":
                return self._json(self._judge(body["ref"]))
            if self.path == "/api/sync":
                return self._json(self._sync(body.get("group")))
            if self.path == "/api/track":
                return self._json(self._track(body))
            self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 500)

    def _status(self) -> dict:
        cfg = load_projects()
        conn = db.connect()
        groups = sorted({s["group"] for s in cfg["projects"].values()})
        counts = {g: conn.execute("SELECT COUNT(*) FROM issues WHERE grp = ?", (g,)).fetchone()[0]
                  for g in groups}
        last = conn.execute("SELECT MAX(last_run) FROM sync_state").fetchone()[0]
        return {"groups": groups, "pool": counts, "last_sync": last, "ai_unavailable": _ai_status(),
                "model": cfg["ai"]["model"], "hunt_size": cfg["ai"]["hunt_size"],
                "gitlab_token": gitlab.has_token()}

    def _list(self, q: dict) -> dict:
        projects = [n for n, s in load_projects()["projects"].items()
                    if not q.get("group") or s["group"] == q["group"]]
        ranked, rejected, total = pool.candidates(
            db.connect(), projects, q.get("mode", "quickwin"),
            include_assessed=q.get("all") == "1", no_filter=q.get("no_filter") == "1")
        return {"candidates": ranked[:int(q.get("limit", 50))], "rejected": dict(rejected),
                "total": total}

    def _issue(self, ref: str) -> dict:
        conn = db.connect()
        row = dossier.resolve(conn, ref)
        text = dossier.build(conn, row)
        t = conn.execute("SELECT * FROM tracking WHERE key = ?", (row["key"],)).fetchone()
        tracking = dict(t) if t else None
        if tracking and tracking.get("verdict"):
            tracking["verdict"] = json.loads(tracking["verdict"])
        return {"key": row["key"], "title": row["title"], "url": row["url"],
                "dossier": text, "tracking": tracking}

    def _judge(self, ref: str) -> dict:
        from . import judge
        conn = db.connect()
        try:
            return judge.judge(conn, dossier.resolve(conn, ref))
        except judge.JudgeError as e:
            return {"error": str(e)}

    def _sync(self, group: str | None) -> dict:
        if not _sync_lock.acquire(blocking=False):
            return {"error": "a sync is already running"}
        try:
            cfg = load_projects()
            conn = db.connect()
            out = {}
            for g in sorted({s["group"] for s in cfg["projects"].values()}):
                if group and g != group:
                    continue
                specs = {n: s for n, s in cfg["projects"].items() if s["group"] == g}
                out[g] = pool.refresh(conn, g, specs, cfg["pool"])
            return {"synced": out}
        finally:
            _sync_lock.release()

    def _track(self, body: dict) -> dict:
        conn = db.connect()
        row = dossier.resolve(conn, body["ref"])
        fields = {k: body[k] for k in ("state", "decision") if body.get(k)}
        db.update_tracking(conn, row["key"], **fields)
        return {"ok": True, "key": row["key"], **fields}


def serve(port: int, open_browser: bool = True) -> None:
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    except OSError as e:
        sys.exit(f"Can't listen on port {port} ({e.strerror}). Is dh serve already running? "
                 f"Try `dh serve --port {port + 1}`.")
    url = f"http://127.0.0.1:{port}/"
    print(f"drupal-hunter UI on {url}  (Ctrl+C to stop)", file=sys.stderr)
    if reason := _ai_status():
        print("Claude API judging is off: " + reason.splitlines()[0], file=sys.stderr)
    if open_browser:
        threading.Timer(0.5, webbrowser.open, (url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
