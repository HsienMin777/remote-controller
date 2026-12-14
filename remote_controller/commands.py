"""Validated command dispatch: every message from the phone goes through `CommandHandler.handle`.

Untrusted input is validated here (types, ranges, whitelists) before it can reach the backend.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from .backend import InputBackend

MAX_TEXT = 2000
MAX_DELTA = 400            # px per message, protects against a flood of giant moves
SHUTDOWN_RANGE = (30, 3600)

# Named key actions the UI can send. Only these combinations can be pressed remotely.
KEY_ACTIONS: dict[str, tuple[str, ...]] = {
    "enter": ("enter",), "backspace": ("backspace",), "escape": ("esc",), "tab": ("tab",),
    "space": ("space",), "up": ("up",), "down": ("down",), "left": ("left",), "right": ("right",),
    "play_pause": ("playpause",), "next_track": ("nexttrack",), "prev_track": ("prevtrack",),
    "volume_up": ("volumeup",), "volume_down": ("volumedown",), "mute": ("volumemute",),
    "slide_next": ("pagedown",), "slide_prev": ("pageup",), "slideshow_start": ("f5",),
    "fullscreen": ("f11",), "alt_tab": ("alt", "tab"), "copy": ("ctrl", "c"), "paste": ("ctrl", "v"),
    "undo": ("ctrl", "z"), "close_tab": ("ctrl", "w"), "new_tab": ("ctrl", "t"),
    "show_desktop": ("win", "d"),
}


class CommandError(ValueError):
    pass


def accelerate(dx: float, dy: float, sensitivity: float = 1.0) -> tuple[float, float]:
    """Pointer acceleration: slow swipes stay precise, fast swipes cover the whole screen."""
    speed = math.hypot(dx, dy)
    gain = sensitivity * (1.0 + min(speed, 60) / 15)   # 1x .. 5x
    return dx * gain, dy * gain


def _number(data: dict, key: str, low: float, high: float, default: float = 0.0) -> float:
    value = data.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise CommandError(f"{key} must be a number")
    return max(low, min(high, float(value)))


@dataclass
class CommandHandler:
    backend: InputBackend
    sensitivity: float = 1.5
    _dragging: bool = False
    _shutdown_at: float | None = None

    def handle(self, command: str, data: dict | None = None) -> dict:
        data = data or {}
        if not isinstance(data, dict):
            raise CommandError("payload must be an object")
        method = getattr(self, f"cmd_{command}", None)
        if method is None:
            raise CommandError(f"unknown command: {command}")
        return method(data) or {"ok": True}

    # ------------------------------------------------------------------ pointer
    def cmd_move(self, data):
        dx = _number(data, "dx", -MAX_DELTA, MAX_DELTA)
        dy = _number(data, "dy", -MAX_DELTA, MAX_DELTA)
        sensitivity = _number(data, "sensitivity", 0.2, 5.0, self.sensitivity)
        self.backend.move(*accelerate(dx, dy, sensitivity))

    def cmd_click(self, data):
        button = data.get("button", "left")
        if button not in ("left", "right", "middle"):
            raise CommandError("invalid button")
        clicks = int(_number(data, "clicks", 1, 2, 1))
        self.backend.click(button, clicks)

    def cmd_drag(self, data):
        state = data.get("state")
        if state == "start" and not self._dragging:
            self._dragging = True
            self.backend.mouse_down()
        elif state == "end" and self._dragging:
            self._dragging = False
            self.backend.mouse_up()
        elif state not in ("start", "end"):
            raise CommandError("drag state must be start or end")

    def cmd_scroll(self, data):
        dy = _number(data, "dy", -50, 50)
        dx = _number(data, "dx", -50, 50)
        self.backend.scroll(round(dy), round(dx))

    # ------------------------------------------------------------------ keyboard
    def cmd_type(self, data):
        text = data.get("text", "")
        if not isinstance(text, str) or not text:
            raise CommandError("text is required")
        if len(text) > MAX_TEXT:
            raise CommandError(f"text longer than {MAX_TEXT} characters")
        self.backend.type_text(text)
        if data.get("enter"):
            self.backend.press("enter")

    def cmd_key(self, data):
        action = data.get("action")
        if action not in KEY_ACTIONS:
            raise CommandError(f"key action not allowed: {action}")
        self.backend.press(*KEY_ACTIONS[action])

    # ------------------------------------------------------------------ system
    def cmd_open_url(self, data):
        url = str(data.get("url", "")).strip()
        explicit_scheme = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*):(?!\d)", url)  # "host:8080" is not a scheme
        if explicit_scheme and explicit_scheme.group(1).lower() not in ("http", "https"):
            raise CommandError("only http(s) URLs can be opened")
        if not explicit_scheme:
            url = "https://" + url
        parsed = urlparse(url)
        try:
            parsed.port  # raises ValueError for garbage such as "host:abc"
        except ValueError:
            raise CommandError("invalid URL") from None
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise CommandError("only http(s) URLs can be opened")
        self.backend.open_url(url)
        return {"ok": True, "url": url}

    def cmd_lock(self, data):
        self.backend.lock_screen()

    def cmd_shutdown(self, data):
        if data.get("confirm") is not True:
            raise CommandError("shutdown requires confirm: true")
        seconds = int(_number(data, "seconds", *SHUTDOWN_RANGE, default=60))
        self.backend.schedule_shutdown(seconds)
        self._shutdown_at = time.time() + seconds
        return {"ok": True, "seconds": seconds}

    def cmd_cancel_shutdown(self, data):
        self.backend.cancel_shutdown()
        self._shutdown_at = None

    def release(self) -> None:
        """Called when a client disconnects: never leave the mouse button held down."""
        if self._dragging:
            self._dragging = False
            self.backend.mouse_up()
