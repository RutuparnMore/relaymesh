"""Password hashing and strictly segregated dual-plane JWT authentication + live revocation."""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.db.base import DataStore

USER_AUDIENCE = "communication_plane"
USER_MFA_SETUP_AUDIENCE = "user_mfa_setup"
USER_MFA_VERIFY_AUDIENCE = "user_mfa_verify"
OBSERVER_AUDIENCE = "observation_plane"
OBSERVER_MFA_SETUP_AUDIENCE = "observer_mfa_setup"
OBSERVER_MFA_VERIFY_AUDIENCE = "observer_mfa_verify"
OBSERVER_SCOPE = "connections_metadata"

_bearer = HTTPBearer(auto_error=False)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


# Dummy hash for constant-time rejection when email doesn't exist (prevents timing enumeration)
DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"constant-time-dummy-value", bcrypt.gensalt(rounds=12)).decode(
    "utf-8"
)


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str
    name: str
    role: Literal["member", "lead", "admin"]
    team_id: str
    designation: str
    token_version: int
    mfa_verified: bool
    expires_at: datetime


@dataclass(frozen=True)
class AuthenticatedObserver:
    id: str
    name: str
    admin_user_id: str
    scope: Literal["connections_metadata"]
    token_version: int
    mfa_verified: bool
    expires_at: datetime


# ---- Communication Plane (User) MFA Challenge & Session Tokens ----
def create_user_mfa_challenge_token(
    user: dict,
    *,
    purpose: Literal["mfa_setup", "mfa_verify"],
    settings: Settings | None = None,
) -> tuple[str, int]:
    cfg = settings or get_settings()
    ttl_seconds = cfg.user_mfa_challenge_minutes * 60
    now = utc_now()
    aud = USER_MFA_SETUP_AUDIENCE if purpose == "mfa_setup" else USER_MFA_VERIFY_AUDIENCE
    payload = {
        "sub": str(user["id"]),
        "principal_type": "user_mfa_challenge",
        "purpose": purpose,
        "aud": aud,
        "iss": "cross-team-observer",
        "ver": int(user.get("token_version", 1)),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, cfg.user_jwt_secret, algorithm=cfg.jwt_algorithm)
    return token, ttl_seconds


def decode_user_mfa_challenge_token(
    token: str,
    *,
    expected_purpose: Literal["mfa_setup", "mfa_verify"],
    settings: Settings | None = None,
) -> dict:
    cfg = settings or get_settings()
    expected_aud = (
        USER_MFA_SETUP_AUDIENCE if expected_purpose == "mfa_setup" else USER_MFA_VERIFY_AUDIENCE
    )
    try:
        payload = jwt.decode(
            token,
            cfg.user_jwt_secret,
            algorithms=[cfg.jwt_algorithm],
            audience=expected_aud,
            issuer="cross-team-observer",
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA challenge expired. Please restart sign-in.",
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MFA challenge token.",
        ) from exc

    if (
        payload.get("principal_type") != "user_mfa_challenge"
        or payload.get("purpose") != expected_purpose
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid MFA challenge purpose.",
        )
    return payload


def create_user_token(user: dict, settings: Settings | None = None) -> tuple[str, int]:
    cfg = settings or get_settings()
    if user.get("role") not in {"member", "lead", "admin"}:
        raise ValueError("Invalid user role for communication plane token.")
    ttl_seconds = cfg.jwt_expire_minutes * 60
    now = utc_now()
    payload = {
        "sub": str(user["id"]),
        "principal_type": "user",
        "aud": USER_AUDIENCE,
        "iss": "cross-team-observer",
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
        "team_id": str(user["team_id"]),
        "designation": user.get("designation", ""),
        "mfa_verified": True,
        "ver": int(user.get("token_version", 1)),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, cfg.user_jwt_secret, algorithm=cfg.jwt_algorithm)
    return token, ttl_seconds


def set_user_cookie(response: Response, token: str, max_age: int, settings: Settings) -> None:
    response.set_cookie(
        key=settings.user_cookie_name,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="strict",
        secure=settings.user_cookie_secure or settings.is_prod,
        path="/",
    )


def clear_user_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.user_cookie_name,
        httponly=True,
        samesite="strict",
        secure=settings.user_cookie_secure or settings.is_prod,
        path="/",
    )


def decode_user_token(token: str, settings: Settings | None = None) -> AuthenticatedUser:
    cfg = settings or get_settings()
    try:
        unverified = jwt.decode(token, options={"verify_signature": False, "verify_aud": False})
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token.") from exc

    if (
        unverified.get("principal_type") in {"observer", "observer_mfa_challenge"}
        or unverified.get("scope") == OBSERVER_SCOPE
        or unverified.get("role") == "observer"
        or unverified.get("aud")
        in {OBSERVER_AUDIENCE, OBSERVER_MFA_SETUP_AUDIENCE, OBSERVER_MFA_VERIFY_AUDIENCE}
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Observer tokens are strictly forbidden on communication plane routes.",
        )
    if unverified.get("principal_type") == "user_mfa_challenge":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Complete 2FA verification before accessing the Team Workspace.",
        )

    try:
        payload = jwt.decode(
            token,
            cfg.user_jwt_secret,
            algorithms=[cfg.jwt_algorithm],
            audience=USER_AUDIENCE,
            issuer="cross-team-observer",
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired.") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid user token.") from exc

    if (
        payload.get("principal_type") != "user"
        or payload.get("scope") == OBSERVER_SCOPE
        or payload.get("mfa_verified") is not True
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verified MFA user session required.",
        )

    role = payload.get("role")
    if role not in {"member", "lead", "admin"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid user role.")

    return AuthenticatedUser(
        id=str(payload["sub"]),
        email=str(payload["email"]),
        name=str(payload["name"]),
        role=role,
        team_id=str(payload["team_id"]),
        designation=str(payload.get("designation", "")),
        token_version=int(payload.get("ver", 0)),
        mfa_verified=True,
        expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc),
    )


async def validate_live_user_session(
    token: str,
    store: DataStore,
    settings: Settings,
) -> AuthenticatedUser:
    """Validates JWT signature, MFA claim, AND live DB token_version / role / team."""
    decoded = decode_user_token(token, settings)
    user = await store.get_user(decoded.id)
    if (
        user is None
        or not user.get("totp_enabled", False)
        or int(user.get("token_version", 1)) != decoded.token_version
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Workspace session has been revoked. Please sign in again.",
        )
    return AuthenticatedUser(
        id=user["id"],
        email=user["email"],
        name=user["name"],
        role=user["role"],
        team_id=user["team_id"],
        designation=user.get("designation", ""),
        token_version=int(user.get("token_version", 1)),
        mfa_verified=True,
        expires_at=decoded.expires_at,
    )


# ---- Observation Plane (Admin + MFA) Challenge & Session Tokens ----
def create_observer_mfa_challenge_token(
    observer: dict,
    *,
    purpose: Literal["mfa_setup", "mfa_verify"],
    settings: Settings | None = None,
) -> tuple[str, int]:
    cfg = settings or get_settings()
    ttl_seconds = cfg.observer_mfa_challenge_minutes * 60
    now = utc_now()
    aud = OBSERVER_MFA_SETUP_AUDIENCE if purpose == "mfa_setup" else OBSERVER_MFA_VERIFY_AUDIENCE
    payload = {
        "sub": str(observer["id"]),
        "admin_user_id": str(observer["admin_user_id"]),
        "principal_type": "observer_mfa_challenge",
        "purpose": purpose,
        "aud": aud,
        "iss": "cross-team-observer",
        "ver": int(observer.get("token_version", 1)),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, cfg.observer_jwt_secret, algorithm=cfg.jwt_algorithm)
    return token, ttl_seconds


def decode_observer_mfa_challenge_token(
    token: str,
    *,
    expected_purpose: Literal["mfa_setup", "mfa_verify"],
    settings: Settings | None = None,
) -> dict:
    cfg = settings or get_settings()
    expected_aud = (
        OBSERVER_MFA_SETUP_AUDIENCE
        if expected_purpose == "mfa_setup"
        else OBSERVER_MFA_VERIFY_AUDIENCE
    )
    try:
        payload = jwt.decode(
            token,
            cfg.observer_jwt_secret,
            algorithms=[cfg.jwt_algorithm],
            audience=expected_aud,
            issuer="cross-team-observer",
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA challenge expired. Please restart sign-in.",
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MFA challenge token.",
        ) from exc

    if (
        payload.get("principal_type") != "observer_mfa_challenge"
        or payload.get("purpose") != expected_purpose
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid MFA challenge purpose.",
        )
    return payload


def create_observer_token(observer: dict, settings: Settings | None = None) -> tuple[str, int]:
    cfg = settings or get_settings()
    ttl_seconds = cfg.observer_jwt_expire_minutes * 60
    now = utc_now()
    payload = {
        "sub": str(observer["id"]),
        "admin_user_id": str(observer["admin_user_id"]),
        "principal_type": "observer",
        "aud": OBSERVER_AUDIENCE,
        "iss": "cross-team-observer",
        "name": observer["name"],
        "scope": OBSERVER_SCOPE,
        "mfa_verified": True,
        "ver": int(observer.get("token_version", 1)),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl_seconds)).timestamp()),
    }
    token = jwt.encode(payload, cfg.observer_jwt_secret, algorithm=cfg.jwt_algorithm)
    return token, ttl_seconds


def set_observer_cookie(response: Response, token: str, max_age: int, settings: Settings) -> None:
    response.set_cookie(
        key=settings.observer_cookie_name,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="strict",
        secure=settings.observer_cookie_secure or settings.is_prod,
        path="/",
    )


def clear_observer_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.observer_cookie_name,
        httponly=True,
        samesite="strict",
        secure=settings.observer_cookie_secure or settings.is_prod,
        path="/",
    )


def decode_observer_token(token: str, settings: Settings | None = None) -> AuthenticatedObserver:
    cfg = settings or get_settings()
    try:
        unverified = jwt.decode(token, options={"verify_signature": False, "verify_aud": False})
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token.") from exc

    if (
        unverified.get("principal_type") in {"user", "user_mfa_challenge"}
        or unverified.get("aud")
        in {USER_AUDIENCE, USER_MFA_SETUP_AUDIENCE, USER_MFA_VERIFY_AUDIENCE}
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User tokens cannot access the Observer Console. Admin MFA verification required.",
        )
    if unverified.get("principal_type") == "observer_mfa_challenge":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Complete 2FA verification before accessing the Observer Console.",
        )

    try:
        payload = jwt.decode(
            token,
            cfg.observer_jwt_secret,
            algorithms=[cfg.jwt_algorithm],
            audience=OBSERVER_AUDIENCE,
            issuer="cross-team-observer",
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Observer session expired.",
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid observer token.",
        ) from exc

    if (
        payload.get("principal_type") != "observer"
        or payload.get("scope") != OBSERVER_SCOPE
        or payload.get("mfa_verified") is not True
        or not payload.get("admin_user_id")
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verified admin-observer MFA session required.",
        )

    return AuthenticatedObserver(
        id=str(payload["sub"]),
        name=str(payload["name"]),
        admin_user_id=str(payload["admin_user_id"]),
        scope=OBSERVER_SCOPE,
        token_version=int(payload.get("ver", 0)),
        mfa_verified=True,
        expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=timezone.utc),
    )


async def validate_live_observer_session(
    token: str,
    store: DataStore,
    settings: Settings,
) -> AuthenticatedObserver:
    decoded = decode_observer_token(token, settings)
    obs = await store.get_observer_by_id(decoded.id)
    if (
        obs is None
        or not obs.get("is_active", True)
        or not obs.get("totp_enabled", False)
        or obs.get("admin_user_id") != decoded.admin_user_id
        or int(obs.get("token_version", 1)) != decoded.token_version
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Observer session has been revoked. Please sign in again.",
        )
    return decoded


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    token: str | None = None
    if credentials is not None and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    else:
        token = request.cookies.get(settings.user_cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing workspace authentication.",
        )
    store: DataStore = request.app.state.store
    return await validate_live_user_session(token, store, settings)


async def require_admin(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required.",
        )
    return user


async def get_current_observer(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedObserver:
    token: str | None = None
    if credentials is not None and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    else:
        token = request.cookies.get(settings.observer_cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin observer authentication required.",
        )
    store: DataStore = request.app.state.store
    return await validate_live_observer_session(token, store, settings)


def sign_local_file_key(object_key: str, expire_seconds: int, secret: str) -> str:
    expires_at = int(time.time()) + expire_seconds
    payload = f"{object_key}:{expires_at}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"{expires_at}.{sig}"


def verify_local_file_signature(object_key: str, sig_token: str, secret: str) -> bool:
    try:
        exp_str, provided_sig = sig_token.split(".", 1)
        expires_at = int(exp_str)
    except (ValueError, AttributeError):
        return False
    if expires_at < int(time.time()):
        return False
    payload = f"{object_key}:{expires_at}".encode("utf-8")
    expected_sig = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_sig, provided_sig)


def reject_write_on_observer(request: Request) -> None:
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        raise HTTPException(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            detail="Observation plane is strictly read-only.",
        )
