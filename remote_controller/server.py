"""Flask + Socket.IO server: serves the mobile web app and relays authenticated commands."""
from __future__ import annotations

import argparse
import logging
import mimetypes
import platform
import socket
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from flask_socketio import SocketIO, disconnect

from .auth import PairingAuth
from .backend import InputBackend, default_backend
from .commands import KEY_ACTIONS, CommandError, CommandHandler
from .news import LineNotifier, NewsService, format_for_line

STATIC_DIR = Path(__file__).parent / "static"

# Windows often maps .js to text/plain in the registry; combined with the nosniff header below the
# browser would refuse to run app.js, so register the correct types explicitly.
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/manifest+json", ".json")
mimetypes.add_type("image/svg+xml", ".svg")
log = logging.getLogger("remote_controller")


def local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))  # no packet is sent; this just picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def create_app(backend: InputBackend | None = None, auth: PairingAuth | None = None,
               news: NewsService | None = None, notifier: LineNotifier | None = None):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    socketio = SocketIO(app, async_mode="threading")  # default CORS policy: same origin only

    backend = backend or default_backend()
    auth = auth or PairingAuth()
    news = news or NewsService()
    notifier = notifier or LineNotifier()
    handlers: dict[str, CommandHandler] = {}

    app.extensions["remote_controller"] = {"auth": auth, "backend": backend, "handlers": handlers}

    def bearer() -> str | None:
        header = request.headers.get("Authorization", "")
        return header[7:] if header.startswith("Bearer ") else None

    def require_auth():
        if not auth.valid(bearer()):
            return jsonify({"ok": False, "error": "unauthorized"}), 401
        return None

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"   # the pairing code may be in the URL
        resp.headers["Cache-Control"] = "no-store"
        return resp

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC_DIR, name)

    # ------------------------------------------------------------------ REST API
    @app.post("/api/pair")
    def pair():
        ip = request.remote_addr or "unknown"
        wait = auth.locked_out(ip)
        if wait:
            return jsonify({"ok": False, "error": f"too many attempts, retry in {int(wait)}s"}), 429
        code = (request.get_json(silent=True) or {}).get("code", "")
        token = auth.pair(str(code), ip)
        if not token:
            log.warning("failed pairing attempt from %s", ip)
            return jsonify({"ok": False, "error": "wrong pairing code"}), 403
        log.info("device paired from %s", ip)
        return jsonify({"ok": True, "token": token})

    @app.get("/api/status")
    def status():
        if (denied := require_auth()):
            return denied
        return jsonify({"ok": True, "host": socket.gethostname(), "platform": platform.system(),
                        "devices": auth.device_count, "line": notifier.enabled,
                        "keys": sorted(KEY_ACTIONS)})

    @app.post("/api/command")
    def http_command():
        """HTTP fallback for networks that block WebSockets."""
        if (denied := require_auth()):
            return denied
        body = request.get_json(silent=True) or {}
        handler = handlers.setdefault("http", CommandHandler(backend))
        try:
            return jsonify(handler.handle(str(body.get("command", "")), body.get("data")))
        except CommandError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    @app.get("/api/news")
    def get_news():
        if (denied := require_auth()):
            return denied
        try:
            items = news.headlines(limit=int(request.args.get("limit", 15)))
        except Exception as exc:  # network / parsing failure should not crash the server
            log.warning("news fetch failed: %s", exc)
            return jsonify({"ok": False, "error": "news source unavailable"}), 502
        return jsonify({"ok": True, "items": [{"title": h.title, "url": h.url} for h in items]})

    @app.post("/api/news/line")
    def push_news():
        if (denied := require_auth()):
            return denied
        if not notifier.enabled:
            return jsonify({"ok": False, "error": "LINE is not configured"}), 400
        try:
            notifier.push(format_for_line(news.headlines()))
        except Exception as exc:
            log.warning("LINE push failed: %s", exc)
            return jsonify({"ok": False, "error": "LINE push failed"}), 502
        return jsonify({"ok": True})

    @app.post("/api/revoke")
    def revoke():
        if (denied := require_auth()):
            return denied
        auth.revoke_all()
        print(f"\n[remote-controller] all devices signed out. New pairing code: {auth.code}\n")
        return jsonify({"ok": True})

    # ------------------------------------------------------------------ WebSocket
    @socketio.on("connect")
    def on_connect(auth_payload=None):
        token = (auth_payload or {}).get("token") if isinstance(auth_payload, dict) else None
        if not auth.valid(token):
            return False  # rejects the connection
        handlers[request.sid] = CommandHandler(backend)

    @socketio.on("disconnect")
    def on_disconnect(*_):
        handler = handlers.pop(request.sid, None)
        if handler:
            handler.release()

    @socketio.on("cmd")
    def on_command(message):
        handler = handlers.get(request.sid)
        if handler is None:
            disconnect()
            return {"ok": False, "error": "unauthorized"}
        if not isinstance(message, dict):
            return {"ok": False, "error": "invalid message"}
        try:
            return handler.handle(str(message.get("command", "")), message.get("data"))
        except CommandError as exc:
            return {"ok": False, "error": str(exc)}

    return app, socketio


def print_banner(url: str, code: str) -> None:
    pair_url = f"{url}?code={code}"
    print("\n" + "=" * 56)
    print("  Remote Controller is running")
    print(f"  Open on your phone : {url}")
    print(f"  Pairing code      : {code}")
    print("=" * 56)
    try:
        import qrcode

        qr = qrcode.QRCode(border=1)
        qr.add_data(pair_url)
        qr.print_ascii(invert=True)
        print("  Scan the QR code to pair automatically.\n")
    except ImportError:
        print("  (pip install qrcode to show a QR code here)\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="remote_controller", description="Control this computer from your phone.")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--dry-run", action="store_true", help="log commands instead of moving the real mouse")
    parser.add_argument("--line", action="store_true", help="push the pairing link to LINE on start-up")
    args = parser.parse_args(argv)

    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    backend = None
    if args.dry_run:
        from .backend import RecordingBackend
        backend = RecordingBackend()
    auth = PairingAuth()
    notifier = LineNotifier()
    app, socketio = create_app(backend=backend, auth=auth, notifier=notifier)

    url = f"http://{local_ip()}:{args.port}/"
    print_banner(url, auth.code)
    if args.line:
        if notifier.enabled:
            notifier.push(f"Remote Controller 已啟動\n{url}?code={auth.code}")
        else:
            print("[remote-controller] --line ignored: LINE_CHANNEL_ACCESS_TOKEN / LINE_USER_ID not set")

    socketio.run(app, host=args.host, port=args.port, allow_unsafe_werkzeug=True)
