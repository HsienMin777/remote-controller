"""Pairing-code authentication.

On start-up the server creates a random 6-digit pairing code. A phone that enters the code (or scans the
QR code whose URL already contains it) receives a session token; every HTTP request and WebSocket
connection must carry that token. Wrong codes are rate-limited per client IP to stop brute forcing.
"""
from __future__ import annotations

import hmac
import secrets
import time
from dataclasses import dataclass, field


@dataclass
class PairingAuth:
    max_failures: int = 5
    lockout_seconds: int = 300
    session_ttl: int = 12 * 3600
    code: str = field(default_factory=lambda: f"{secrets.randbelow(10**6):06d}")
    _sessions: dict = field(default_factory=dict)      # token -> expiry
    _failures: dict = field(default_factory=dict)      # ip -> (count, first_failure_time)

    def locked_out(self, ip: str, now: float | None = None) -> float:
        """Seconds the IP is still locked out for (0 = not locked)."""
        now = time.time() if now is None else now
        count, since = self._failures.get(ip, (0, now))
        if count >= self.max_failures:
            remaining = since + self.lockout_seconds - now
            if remaining > 0:
                return remaining
            self._failures.pop(ip, None)
        return 0.0

    def pair(self, code: str, ip: str, now: float | None = None) -> str | None:
        """Exchange the pairing code for a session token, or None if wrong / locked out."""
        now = time.time() if now is None else now
        if self.locked_out(ip, now):
            return None
        if not hmac.compare_digest(str(code).strip(), self.code):
            count, since = self._failures.get(ip, (0, now))
            self._failures[ip] = (count + 1, since if count else now)
            return None
        self._failures.pop(ip, None)
        token = secrets.token_urlsafe(32)
        self._sessions[token] = now + self.session_ttl
        return token

    def valid(self, token: str | None, now: float | None = None) -> bool:
        if not token:
            return False
        now = time.time() if now is None else now
        expiry = self._sessions.get(token)
        if expiry is None or expiry < now:
            self._sessions.pop(token, None)
            return False
        return True

    def revoke_all(self) -> None:
        """Disconnect every paired device and rotate the code (e.g. after a phone is lost)."""
        self._sessions.clear()
        self.code = f"{secrets.randbelow(10**6):06d}"

    @property
    def device_count(self) -> int:
        now = time.time()
        return sum(1 for expiry in self._sessions.values() if expiry >= now)
