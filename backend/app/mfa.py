"""RFC 6238 TOTP MFA, Fernet encryption-at-rest, QR SVG generation, and brute-force lockout."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import math
import secrets
import struct
import time
from collections import defaultdict, deque
from urllib.parse import quote

import segno
from cryptography.fernet import Fernet, InvalidToken

from app.config import Settings


def generate_totp_secret() -> str:
    """Generates a 160-bit CSPRNG Base32 secret compatible with all authenticator apps."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _normalize_b32(secret: str) -> bytes:
    cleaned = secret.strip().replace(" ", "").upper()
    padding = (-len(cleaned)) % 8
    return base64.b32decode(cleaned + ("=" * padding), casefold=True)


def generate_totp_code(
    secret: str,
    *,
    for_time: float | None = None,
    step: int = 30,
    digits: int = 6,
) -> str:
    counter = int((for_time if for_time is not None else time.time()) // step)
    key = _normalize_b32(secret)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return str(code_int).zfill(digits)


def verify_totp_code(
    secret: str,
    code: str,
    *,
    last_used_step: int | None = None,
    step: int = 30,
    window: int = 1,
    digits: int = 6,
    now: float | None = None,
) -> tuple[bool, int | None]:
    """Verifies a 6-digit RFC 6238 code with constant-time compare and replay protection."""
    cleaned = code.strip().replace(" ", "")
    if len(cleaned) != digits or not cleaned.isdigit():
        return False, None
    current_step = int((now if now is not None else time.time()) // step)
    for delta in range(-window, window + 1):
        candidate_step = current_step + delta
        if last_used_step is not None and candidate_step <= last_used_step:
            continue
        expected = generate_totp_code(secret, for_time=candidate_step * step, step=step, digits=digits)
        if hmac.compare_digest(expected, cleaned):
            return True, candidate_step
    return False, None


def build_otpauth_uri(secret: str, account_name: str, issuer: str = "RelayMesh Observer") -> str:
    label = quote(f"{issuer}:{account_name}", safe=":")
    return (
        f"otpauth://totp/{label}"
        f"?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
    )


def render_qr_data_uri(otpauth_uri: str) -> str:
    """Renders an inline SVG QR code data URI (zero external CDN requests)."""
    qr = segno.make(otpauth_uri, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", xmldecl=False, scale=5, border=2, dark="#0f172a", light="#ffffff")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def _derive_fernet(settings: Settings, *, plane: str = "observer") -> Fernet:
    if plane == "user":
        material = settings.user_mfa_encryption_key or f"user-mfa:{settings.user_jwt_secret}"
    else:
        material = settings.observer_mfa_encryption_key or f"mfa:{settings.observer_jwt_secret}"
    key = base64.urlsafe_b64encode(hashlib.sha256(material.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_totp_secret(secret: str, settings: Settings, *, plane: str = "observer") -> str:
    return _derive_fernet(settings, plane=plane).encrypt(secret.encode("utf-8")).decode("utf-8")


def decrypt_totp_secret(ciphertext: str, settings: Settings, *, plane: str = "observer") -> str:
    try:
        return _derive_fernet(settings, plane=plane).decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError(f"Unable to decrypt {plane} MFA secret.") from exc


class FailedAttemptGuard:
    """Sliding-window brute-force lockout guard keyed by IP and account."""

    def __init__(self, *, max_attempts: int = 5, window_seconds: int = 900) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    def _prune(self, bucket: deque[float], now: float) -> None:
        cutoff = now - self._window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

    async def check_locked(self, keys: list[str]) -> int:
        """Returns retry-after seconds if any key is locked out, else 0."""
        now = time.monotonic()
        retry_after = 0
        async with self._lock:
            for key in keys:
                bucket = self._attempts.get(key)
                if not bucket:
                    continue
                self._prune(bucket, now)
                if len(bucket) >= self._max_attempts:
                    wait = math.ceil((bucket[0] + self._window_seconds) - now)
                    retry_after = max(retry_after, max(1, wait))
        return retry_after

    async def record_failure(self, keys: list[str]) -> int:
        """Records a failed attempt across keys and returns retry-after if newly locked."""
        now = time.monotonic()
        retry_after = 0
        async with self._lock:
            for key in keys:
                bucket = self._attempts[key]
                self._prune(bucket, now)
                bucket.append(now)
                if len(bucket) >= self._max_attempts:
                    wait = math.ceil((bucket[0] + self._window_seconds) - now)
                    retry_after = max(retry_after, max(1, wait))
        return retry_after

    async def reset(self, keys: list[str]) -> None:
        async with self._lock:
            for key in keys:
                self._attempts.pop(key, None)
