import pytest

from remote_controller.auth import PairingAuth
from remote_controller.backend import RecordingBackend
from remote_controller.commands import CommandError, CommandHandler, accelerate
from remote_controller.news import Headline, LineNotifier, NewsService, format_for_line, parse_headlines
from remote_controller.server import create_app

NEWS_HTML = """
<ul>
  <li><a data-menutext="颱風動態更新" href="/news/1.aspx">x</a></li>
  <li><a data-menutext="股市收盤" href="https://www.cna.com.tw/news/2.aspx">x</a></li>
  <li><a data-menutext="颱風動態更新" href="/news/1.aspx">dup</a></li>
  <li><a data-menutext="" href="/news/3.aspx">empty</a></li>
</ul>
"""


class FakeNotifier(LineNotifier):
    def __init__(self):
        super().__init__(token="t", user_id="u")
        self.sent = []

    def push(self, text):
        self.sent.append(text)


@pytest.fixture
def env():
    backend = RecordingBackend()
    auth = PairingAuth()
    notifier = FakeNotifier()
    app, socketio = create_app(backend, auth, NewsService(fetch=lambda url: NEWS_HTML), notifier)
    app.testing = True
    return app, socketio, backend, auth, notifier


def paired(app, auth):
    client = app.test_client()
    token = client.post("/api/pair", json={"code": auth.code}).get_json()["token"]
    return client, {"Authorization": f"Bearer {token}"}, token


# ------------------------------------------------------------------ auth

def test_api_requires_pairing(env):
    app, _, backend, _, _ = env
    client = app.test_client()
    assert client.get("/api/status").status_code == 401
    assert client.post("/api/command", json={"command": "click"}).status_code == 401
    assert backend.calls == []


def test_wrong_code_then_lockout(env):
    app, _, _, auth, _ = env
    client = app.test_client()
    for _ in range(auth.max_failures):
        assert client.post("/api/pair", json={"code": "not-it"}).status_code == 403
    # even the right code is refused while locked out
    assert client.post("/api/pair", json={"code": auth.code}).status_code == 429


def test_lockout_expires():
    auth = PairingAuth(max_failures=2, lockout_seconds=60)
    auth.pair("x", "1.2.3.4", now=0)
    auth.pair("x", "1.2.3.4", now=1)
    assert auth.pair(auth.code, "1.2.3.4", now=30) is None
    assert auth.pair(auth.code, "1.2.3.4", now=61) is not None


def test_session_expiry_and_revoke():
    auth = PairingAuth(session_ttl=10)
    old_code = auth.code
    token = auth.pair(old_code, "ip", now=0)
    assert auth.valid(token, now=5) and not auth.valid(token, now=11)
    token = auth.pair(old_code, "ip", now=20)
    auth.revoke_all()
    assert not auth.valid(token)
    assert auth.pair(old_code, "ip2") is None or auth.code == old_code  # code rotated (1-in-a-million collision)


def test_static_assets_have_executable_mime_types(env):
    app, *_ = env
    client = app.test_client()
    assert client.get("/static/app.js").mimetype == "application/javascript"
    assert client.get("/static/style.css").mimetype == "text/css"


def test_security_headers(env):
    app, *_ = env
    resp = app.test_client().get("/")
    assert resp.status_code == 200
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"


# ------------------------------------------------------------------ REST commands

def test_http_command_and_validation(env):
    app, _, backend, auth, _ = env
    client, headers, _ = paired(app, auth)
    assert client.post("/api/command", json={"command": "click", "data": {"button": "right"}},
                       headers=headers).get_json() == {"ok": True}
    assert ("click", ("right", 1)) in backend.calls
    bad = client.post("/api/command", json={"command": "rm_rf"}, headers=headers)
    assert bad.status_code == 400 and "unknown command" in bad.get_json()["error"]


def test_status_lists_devices(env):
    app, _, _, auth, _ = env
    client, headers, _ = paired(app, auth)
    data = client.get("/api/status", headers=headers).get_json()
    assert data["devices"] == 1 and data["line"] is True and "play_pause" in data["keys"]


def test_news_and_line_push(env):
    app, _, _, auth, notifier = env
    client, headers, _ = paired(app, auth)
    items = client.get("/api/news", headers=headers).get_json()["items"]
    assert [i["title"] for i in items] == ["颱風動態更新", "股市收盤"]
    assert client.post("/api/news/line", headers=headers).get_json()["ok"]
    assert "颱風動態更新" in notifier.sent[0]


# ------------------------------------------------------------------ WebSocket

def test_socket_rejects_without_token(env):
    app, socketio, *_ = env
    client = socketio.test_client(app, auth={"token": "forged"})
    assert not client.is_connected()


def test_socket_command_roundtrip_and_drag_release(env):
    app, socketio, backend, auth, _ = env
    _, _, token = paired(app, auth)
    client = socketio.test_client(app, auth={"token": token})
    assert client.is_connected()

    reply = client.emit("cmd", {"command": "move", "data": {"dx": 10, "dy": 0}}, callback=True)
    assert reply == {"ok": True}
    assert backend.calls[-1][0] == "move"

    assert client.emit("cmd", {"command": "key", "data": {"action": "format_c"}}, callback=True)["ok"] is False

    client.emit("cmd", {"command": "drag", "data": {"state": "start"}}, callback=True)
    client.disconnect()
    assert backend.calls[-1] == ("mouse_up", ())   # button is released when the phone disconnects


# ------------------------------------------------------------------ command validation

@pytest.fixture
def handler():
    return CommandHandler(RecordingBackend())


def test_move_is_clamped_and_accelerated(handler):
    handler.handle("move", {"dx": 10_000, "dy": 0, "sensitivity": 1})
    (_, (dx, dy)) = handler.backend.calls[-1]
    assert dx == pytest.approx(accelerate(400, 0, 1)[0]) and dy == 0


def test_acceleration_is_monotonic():
    slow = accelerate(2, 0)[0] / 2
    fast = accelerate(40, 0)[0] / 40
    assert fast > slow


@pytest.mark.parametrize("payload", [{"dx": "1; rm"}, {"dx": float("nan")}, {"dx": True}])
def test_move_rejects_non_numbers(handler, payload):
    with pytest.raises(CommandError):
        handler.handle("move", payload)


def test_type_limits(handler):
    handler.handle("type", {"text": "你好", "enter": True})
    assert handler.backend.calls[-2:] == [("type_text", ("你好",)), ("press", ("enter",))]
    with pytest.raises(CommandError):
        handler.handle("type", {"text": "x" * 5000})


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///C:/Windows", "ftp://example.com",
                                 "data:text/html,hi", "example.com:abc"])
def test_open_url_only_http(handler, url):
    with pytest.raises(CommandError):
        handler.handle("open_url", {"url": url})


@pytest.mark.parametrize("url, expected", [
    ("google.com", "https://google.com"),
    ("localhost:8080/docs", "https://localhost:8080/docs"),
    ("http://192.168.1.2:5000", "http://192.168.1.2:5000"),
])
def test_open_url_adds_scheme(handler, url, expected):
    assert handler.handle("open_url", {"url": url})["url"] == expected


def test_shutdown_needs_confirmation_and_is_clamped(handler):
    with pytest.raises(CommandError):
        handler.handle("shutdown", {"seconds": 60})
    assert handler.handle("shutdown", {"confirm": True, "seconds": 1})["seconds"] == 30
    handler.handle("cancel_shutdown")
    assert handler.backend.calls[-1] == ("cancel_shutdown", ())


def test_key_whitelist(handler):
    handler.handle("key", {"action": "alt_tab"})
    assert handler.backend.calls[-1] == ("press", ("alt", "tab"))


# ------------------------------------------------------------------ news parsing

def test_parse_headlines_dedupes_and_builds_urls():
    items = parse_headlines(NEWS_HTML)
    assert items == [Headline("颱風動態更新", "https://www.cna.com.tw/news/1.aspx"),
                     Headline("股市收盤", "https://www.cna.com.tw/news/2.aspx")]


def test_line_message_respects_limit():
    text = format_for_line([Headline("標題" * 100, "https://x")] * 100)
    assert len(text) <= 4500


def test_news_is_cached():
    calls = []
    service = NewsService(fetch=lambda url: calls.append(url) or NEWS_HTML)
    service.headlines()
    service.headlines()
    assert len(calls) == 1
