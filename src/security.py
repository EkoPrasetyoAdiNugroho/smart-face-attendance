"""Keamanan aplikasi: login admin tanpa state, pembatas laju, dan validasi input."""
from __future__ import annotations

import hashlib
import hmac
import re
import threading
import time
from collections import defaultdict, deque
from pathlib import PurePath
from urllib.parse import urlparse

TOKEN_TTL_SECONDS = 8 * 3600
MIN_PASSWORD_LENGTH = 10
EMPLOYEE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z")


class AdminAuth:
    """Token = "<kedaluwarsa>.<HMAC-SHA256>" yang diturunkan dari password admin.

    Tidak ada penyimpanan sesi, jadi aman di serverless. Mengganti password mencabut semua token.
    """

    def __init__(self, password: str | None):
        self._password = password or ""
        self._key = hashlib.sha256(b"facepass-admin-token|" + self._password.encode()).digest()

    @property
    def configured(self) -> bool:
        return len(self._password) >= MIN_PASSWORD_LENGTH

    def check_password(self, candidate: str) -> bool:
        return self.configured and hmac.compare_digest(candidate.encode(), self._password.encode())

    def _sign(self, expires: int) -> str:
        return hmac.new(self._key, str(expires).encode(), hashlib.sha256).hexdigest()

    def issue_token(self, now: float | None = None) -> str:
        expires = int((time.time() if now is None else now) + TOKEN_TTL_SECONDS)
        return f"{expires}.{self._sign(expires)}"

    def verify_token(self, token: str | None, now: float | None = None) -> bool:
        if not self.configured or not token:
            return False
        expires_text, _, signature = token.partition(".")
        if not (expires_text.isascii() and expires_text.isdigit()):
            return False
        if int(expires_text) < (time.time() if now is None else now):
            return False
        return hmac.compare_digest(signature, self._sign(int(expires_text)))


class RateLimiter:
    """Jendela geser per kunci. Memori per instance, jadi hanya pagar kasar di serverless."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window: float, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        with self._lock:
            if len(self._hits) > 5000:
                self._hits = defaultdict(deque, {k: v for k, v in self._hits.items() if v and current - v[-1] <= window})
            hits = self._hits[key]
            while hits and current - hits[0] > window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(current)
            return True


class BodyTooLarge(Exception):
    """Dilempar dari receive() saat body melebihi batas."""


class BodyLimitMiddleware:
    """Batasi ukuran body request, termasuk yang dikirim chunked tanpa Content-Length."""

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._reject(send)
            return

        received = 0
        started = False

        async def counted_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise BodyTooLarge()
            return message

        async def tracked_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, tracked_send)
        except BodyTooLarge:
            if not started:
                await self._reject(send)

    @staticmethod
    async def _reject(send) -> None:
        body = b'{"detail":"Ukuran request terlalu besar"}'
        headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        await send({"type": "http.response.start", "status": 413, "headers": headers})
        await send({"type": "http.response.body", "body": body})


def clean_label(value: str, field: str, max_len: int) -> str:
    """Rapikan teks bebas (nama/divisi). Tolak awalan rumus Sheet/CSV dan tanda < > agar aman ditampilkan."""
    text = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", value or "")).strip()
    if len(text) > max_len:
        raise ValueError(f"{field} maksimal {max_len} karakter")
    if text[:1] in ("=", "+", "-", "@") or "<" in text or ">" in text:
        raise ValueError(f"{field} tidak boleh diawali = + - @ dan tidak boleh memuat < >")
    return text


def allowed_url(url: str, suffixes: tuple[str, ...], field: str) -> str:
    """Hanya https ke domain yang dikenal, supaya pengaturan tidak bisa dipakai membelokkan API key atau data absensi."""
    clean = url.strip()
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not any(host == s or host.endswith("." + s) for s in suffixes):
        raise ValueError(f"{field} harus https dan berada di domain {', '.join(suffixes)}")
    return clean


def safe_relative_path(value: str, field: str) -> str:
    path = PurePath(value.strip())
    if path.is_absolute() or path.root or path.drive or ".." in path.parts:
        raise ValueError(f"{field} harus path relatif di dalam folder aplikasi")
    return value.strip()
