"""Input backends: the only place that touches the real mouse / keyboard / OS.

`PyAutoGUIBackend` drives the desktop; `RecordingBackend` records calls so the server and command
logic can be tested on any machine (including CI without a display).
"""
from __future__ import annotations

import os
import platform
import subprocess
import webbrowser
from typing import Protocol


class InputBackend(Protocol):
    def move(self, dx: float, dy: float) -> None: ...
    def click(self, button: str = "left", clicks: int = 1) -> None: ...
    def mouse_down(self) -> None: ...
    def mouse_up(self) -> None: ...
    def scroll(self, dy: float, dx: float = 0) -> None: ...
    def type_text(self, text: str) -> None: ...
    def press(self, *keys: str) -> None: ...
    def open_url(self, url: str) -> None: ...
    def lock_screen(self) -> None: ...
    def schedule_shutdown(self, seconds: int) -> None: ...
    def cancel_shutdown(self) -> None: ...


class PyAutoGUIBackend:
    def __init__(self):
        import pyautogui
        import pyperclip

        # pyautogui sleeps PAUSE seconds after every call; touchmove fires far faster than that and
        # the events pile up, so disable it. FAILSAFE (corner abort) is meaningless for remote use.
        pyautogui.PAUSE = 0
        pyautogui.FAILSAFE = False
        self._gui = pyautogui
        self._clipboard = pyperclip
        self._system = platform.system()

    def move(self, dx, dy):
        self._gui.moveRel(dx, dy, _pause=False)

    def click(self, button="left", clicks=1):
        self._gui.click(button=button, clicks=clicks, interval=0.05)

    def mouse_down(self):
        self._gui.mouseDown()

    def mouse_up(self):
        self._gui.mouseUp()

    def scroll(self, dy, dx=0):
        if dy:
            self._gui.scroll(int(dy))
        if dx:
            self._gui.hscroll(int(dx))

    def type_text(self, text):
        # pyautogui.write() cannot type CJK characters; paste through the clipboard instead,
        # then restore whatever the user had copied before.
        previous = None
        try:
            previous = self._clipboard.paste()
        except Exception:
            pass
        self._clipboard.copy(text)
        self._gui.hotkey("command" if self._system == "Darwin" else "ctrl", "v")
        if previous is not None:
            self._clipboard.copy(previous)

    def press(self, *keys):
        if len(keys) == 1:
            self._gui.press(keys[0])
        else:
            self._gui.hotkey(*keys)

    def open_url(self, url):
        webbrowser.open(url)

    def lock_screen(self):
        if self._system == "Windows":
            import ctypes
            ctypes.windll.user32.LockWorkStation()
        elif self._system == "Darwin":
            subprocess.run(["pmset", "displaysleepnow"], check=False)
        else:
            subprocess.run(["loginctl", "lock-session"], check=False)

    def schedule_shutdown(self, seconds):
        if self._system == "Windows":
            subprocess.run(["shutdown", "/s", "/t", str(int(seconds))], check=False)
        else:
            subprocess.run(["shutdown", "-h", f"+{max(1, int(seconds) // 60)}"], check=False)

    def cancel_shutdown(self):
        if self._system == "Windows":
            subprocess.run(["shutdown", "/a"], check=False)
        else:
            subprocess.run(["shutdown", "-c"], check=False)


class RecordingBackend:
    """Test double: records every call as (method, args)."""

    def __init__(self):
        self.calls: list[tuple] = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs) if kwargs else (name, args))
        return record


def default_backend() -> InputBackend:
    if os.environ.get("REMOTE_CONTROLLER_DRY_RUN"):
        return RecordingBackend()
    return PyAutoGUIBackend()
