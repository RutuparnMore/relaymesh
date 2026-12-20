"""Communication Plane authentication router (/api/auth).

Matches the hardened Observation Plane security standard:
- Invite-code-gated signup (EMPLOYEE_SIGNUP_CODE, constant-time compare)
- Mandatory RFC 6238 TOTP 2FA (Fernet-encrypted at rest + replay protection)
- Brute-force lockout (5 failed attempts / 15m -> HTTP 429 + Retry-After)
- Short-lived HttpOnly SameSite=Strict session cookies (default 15m)
- Instant server-side revocation via token_version + full security audit log
"""

from __future__ import annotations

import hmac
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.config import Settings, get_settings
from app.db.base import DataStore, DuplicateEntityError, EntityNotFoundError
from app.deps import get_store
from app.mfa import (
    FailedAttemptGuard,
    build_otpauth_uri,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    render_qr_data_uri,
    verify_totp_code,
)
from app.schemas.auth import (
    AuthUserProfile,
    PublicTeamOption,
    UserLoginRequest,
    UserMfaVerifyRequest,
    UserSessionResponse,
    UserSignupRequest,
    UserStep1Response,
    WorkspaceAuditEntry,
    WorkspaceAuditResponse,
)
from app.security import (
    DUMMY_PASSWORD_HASH,
    AuthenticatedUser,
    clear_user_cookie,
    create_user_mfa_challenge_token,
    create_user_token,
    decode_user_mfa_challenge_token,
    get_current_user,
    hash_password,
    require_admin,
    set_user_cookie,
    utc_now,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_meta(request: Request) -> tuple[str, str]:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = forwarded or (request.client.host if request.client else "unknown")
    ua = request.headers.get("user-agent", "")[:240]
    return ip, ua


def _get_guard(request: Request) -> FailedAttemptGuard:
    return request.app.state.workspace_auth_guard


async def _enforce_not_locked(
    *,
    guard: FailedAttemptGuard,
    keys: list[str],
    store: DataStore,
    actor_hint: str,
    ip: str,
    ua: str,
) -> None:
    retry_after = await guard.check_locked(keys)
    if retry_after > 0:
        await store.append_workspace_audit_event(
            event="workspace_lockout_blocked",
            actor_hint=actor_hint,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail=f"Blocked by brute-force lockout ({retry_after}s remaining).",
            timestamp=utc_now(),
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )


def _check_allowed_email_domain(email: str, settings: Settings) -> None:
    allowed = settings.allowed_signup_domain_list
    if not allowed:
        return
    domain = email.rsplit("@", 1)[-1].lower()
    if domain not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Signup restricted to approved email domains: {', '.join(allowed)}",
        )


async def _issue_user_session(
    *,
    response: Response,
    user: dict,
    store: DataStore,
    settings: Settings,
) -> UserSessionResponse:
    now = utc_now()
    team = await store.get_team(user["team_id"])
    token, expires_in = create_user_token(user, settings)
    set_user_cookie(response, token, expires_in, settings)
    return UserSessionResponse(
        expires_in=expires_in,
        user=AuthUserProfile(
            id=user["id"],
            email=user["email"],
            name=user["name"],
            designation=user["designation"],
            role=user["role"],
            team_id=user["team_id"],
            team_name=team["name"] if team else "",
            mfa_verified=True,
            session_expires_at=now + timedelta(seconds=expires_in),
        ),
    )


@router.get("/teams", response_model=list[PublicTeamOption])
async def list_signup_teams(
    store: DataStore = Depends(get_store),
) -> list[PublicTeamOption]:
    """Minimal team names only for the workspace signup form (no connections/member counts)."""
    teams = await store.list_teams()
    return [PublicTeamOption(id=t["id"], name=t["name"]) for t in teams]


@router.post("/signup", response_model=UserStep1Response, status_code=status.HTTP_201_CREATED)
async def signup_user(
    body: UserSignupRequest,
    request: Request,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> UserStep1Response:
    ip, ua = _client_meta(request)
    email = body.email.lower()
    guard = _get_guard(request)
    keys = [f"ip:{ip}", "employee_signup_global"]

    await _enforce_not_locked(
        guard=guard, keys=keys, store=store, actor_hint=email, ip=ip, ua=ua
    )

    expected_code = str(
        getattr(request.app.state, "employee_signup_code", "") or settings.employee_signup_code
    ).strip()
    if not expected_code:
        await store.append_workspace_audit_event(
            event="workspace_signup_disabled",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Employee signup attempted while EMPLOYEE_SIGNUP_CODE is unset.",
            timestamp=utc_now(),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Employee signup is disabled on this server (EMPLOYEE_SIGNUP_CODE not configured).",
        )

    if not hmac.compare_digest(body.invite_code.strip(), expected_code):
        retry = await guard.record_failure(keys)
        await store.append_workspace_audit_event(
            event="workspace_signup_failed",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Invalid employee invite code." + (f" Locked ({retry}s)." if retry else ""),
            timestamp=utc_now(),
        )
        if retry > 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many invalid invite codes. Locked for {retry} seconds.",
                headers={"Retry-After": str(retry)},
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid employee invite code.",
        )

    _check_allowed_email_domain(email, settings)
    pw_hash = hash_password(body.password)
    try:
        if body.new_team_name:
            # Founding user of a newly created team receives 'lead' (never 'admin' or 'observer').
            _team, user = await store.create_team_and_user(
                team_name=body.new_team_name,
                team_description=body.new_team_description,
                name=body.name,
                email=email,
                password_hash=pw_hash,
                designation=body.designation,
                role="lead",
            )
        else:
            assert body.team_id is not None
            team = await store.get_team(body.team_id)
            if team is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Selected team not found.",
                )
            user = await store.create_user_and_increment_team(
                name=body.name,
                email=email,
                password_hash=pw_hash,
                designation=body.designation,
                role="member",
                team_id=body.team_id,
            )
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DuplicateEntityError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    secret = generate_totp_secret()
    encrypted = encrypt_totp_secret(secret, settings, plane="user")
    staged = await store.stage_user_totp_secret(user["id"], totp_secret_enc=encrypted)
    assert staged is not None
    uri = build_otpauth_uri(secret, email, issuer="RelayMesh Workspace")
    qr_uri = render_qr_data_uri(uri)
    challenge_token, ttl = create_user_mfa_challenge_token(
        staged, purpose="mfa_setup", settings=settings
    )
    await guard.reset(keys)
    await store.append_workspace_audit_event(
        event="workspace_signup_success",
        actor_hint=email,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail=f"Invite code verified; user created ({user['role']}), awaiting TOTP enrollment.",
        timestamp=utc_now(),
    )
    return UserStep1Response(
        status="mfa_setup_required",
        challenge_token=challenge_token,
        expires_in=ttl,
        totp_secret=secret,
        otpauth_uri=uri,
        qr_data_uri=qr_uri,
    )


@router.post("/login", response_model=UserStep1Response)
async def login_step1(
    body: UserLoginRequest,
    request: Request,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> UserStep1Response:
    ip, ua = _client_meta(request)
    email = body.email.lower()
    guard = _get_guard(request)
    keys = [f"ip:{ip}", f"acct:{email}"]

    await _enforce_not_locked(
        guard=guard, keys=keys, store=store, actor_hint=email, ip=ip, ua=ua
    )

    user = await store.get_user_by_email(email)
    pw_hash = user["password_hash"] if user is not None else DUMMY_PASSWORD_HASH
    password_ok = verify_password(body.password, pw_hash)

    if user is None or not password_ok:
        retry = await guard.record_failure(keys)
        await store.append_workspace_audit_event(
            event="workspace_step1_failed",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Invalid email or password." + (f" Locked ({retry}s)." if retry else ""),
            timestamp=utc_now(),
        )
        if retry > 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed attempts. Locked for {retry} seconds.",
                headers={"Retry-After": str(retry)},
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.get("totp_enabled", False):
        secret = generate_totp_secret()
        encrypted = encrypt_totp_secret(secret, settings, plane="user")
        staged = await store.stage_user_totp_secret(user["id"], totp_secret_enc=encrypted)
        assert staged is not None
        uri = build_otpauth_uri(secret, email, issuer="RelayMesh Workspace")
        qr_uri = render_qr_data_uri(uri)
        challenge_token, ttl = create_user_mfa_challenge_token(
            staged, purpose="mfa_setup", settings=settings
        )
        await store.append_workspace_audit_event(
            event="workspace_mfa_setup_initiated",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=True,
            detail="Password verified; awaiting initial TOTP enrollment.",
            timestamp=utc_now(),
        )
        return UserStep1Response(
            status="mfa_setup_required",
            challenge_token=challenge_token,
            expires_in=ttl,
            totp_secret=secret,
            otpauth_uri=uri,
            qr_data_uri=qr_uri,
        )

    challenge_token, ttl = create_user_mfa_challenge_token(
        user, purpose="mfa_verify", settings=settings
    )
    await store.append_workspace_audit_event(
        event="workspace_step1_passed",
        actor_hint=email,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="Password verified; awaiting 2FA code.",
        timestamp=utc_now(),
    )
    return UserStep1Response(
        status="mfa_required",
        challenge_token=challenge_token,
        expires_in=ttl,
    )


@router.post("/mfa/enroll", response_model=UserSessionResponse)
async def user_mfa_enroll(
    body: UserMfaVerifyRequest,
    request: Request,
    response: Response,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> UserSessionResponse:
    ip, ua = _client_meta(request)
    guard = _get_guard(request)
    payload = decode_user_mfa_challenge_token(
        body.challenge_token, expected_purpose="mfa_setup", settings=settings
    )
    user = await store.get_user(str(payload["sub"]))
    actor_hint = user["email"] if user else "unknown"
    keys = [f"ip:{ip}", f"acct:{actor_hint}"]

    await _enforce_not_locked(
        guard=guard, keys=keys, store=store, actor_hint=actor_hint, ip=ip, ua=ua
    )

    if user is None or not user.get("totp_secret_enc"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="MFA setup state is no longer valid.",
        )

    secret = decrypt_totp_secret(user["totp_secret_enc"], settings, plane="user")
    ok, matched_step = verify_totp_code(secret, body.code, last_used_step=None)
    if not ok or matched_step is None:
        retry = await guard.record_failure(keys)
        await store.append_workspace_audit_event(
            event="workspace_mfa_enroll_failed",
            actor_hint=actor_hint,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Invalid authenticator verification code during enrollment.",
            timestamp=utc_now(),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid 6-digit authenticator code.",
            headers={"Retry-After": str(retry)} if retry > 0 else None,
        )

    updated = await store.activate_user_totp(user["id"], last_totp_step=matched_step)
    assert updated is not None
    await guard.reset(keys)
    await store.append_workspace_audit_event(
        event="workspace_mfa_enrolled",
        actor_hint=actor_hint,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="TOTP 2FA activated and HttpOnly Workspace session issued.",
        timestamp=utc_now(),
    )
    return await _issue_user_session(
        response=response, user=updated, store=store, settings=settings
    )


@router.post("/mfa/verify", response_model=UserSessionResponse)
async def user_mfa_verify(
    body: UserMfaVerifyRequest,
    request: Request,
    response: Response,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> UserSessionResponse:
    ip, ua = _client_meta(request)
    guard = _get_guard(request)
    payload = decode_user_mfa_challenge_token(
        body.challenge_token, expected_purpose="mfa_verify", settings=settings
    )
    user = await store.get_user(str(payload["sub"]))
    actor_hint = user["email"] if user else "unknown"
    keys = [f"ip:{ip}", f"acct:{actor_hint}"]

    await _enforce_not_locked(
        guard=guard, keys=keys, store=store, actor_hint=actor_hint, ip=ip, ua=ua
    )

    if user is None or not user.get("totp_enabled", False) or not user.get("totp_secret_enc"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User MFA is not enrolled.",
        )

    secret = decrypt_totp_secret(user["totp_secret_enc"], settings, plane="user")
    ok, matched_step = verify_totp_code(
        secret,
        body.code,
        last_used_step=user.get("last_totp_step"),
    )
    if not ok or matched_step is None:
        retry = await guard.record_failure(keys)
        await store.append_workspace_audit_event(
            event="workspace_mfa_verify_failed",
            actor_hint=actor_hint,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Invalid or replayed 6-digit TOTP code.",
            timestamp=utc_now(),
        )
        if retry > 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed attempts. Locked for {retry} seconds.",
                headers={"Retry-After": str(retry)},
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or already-used 6-digit authenticator code.",
        )

    await store.record_user_totp_step(user["id"], last_totp_step=matched_step)
    await guard.reset(keys)
    await store.append_workspace_audit_event(
        event="workspace_login_success",
        actor_hint=actor_hint,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="Password + TOTP 2FA verified; 15m HttpOnly Workspace session issued.",
        timestamp=utc_now(),
    )
    return await _issue_user_session(
        response=response, user=user, store=store, settings=settings
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def user_logout(
    request: Request,
    response: Response,
    current: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> None:
    ip, ua = _client_meta(request)
    await store.bump_user_token_version(current.id)
    clear_user_cookie(response, settings)
    await store.append_workspace_audit_event(
        event="workspace_logout",
        actor_hint=current.email,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="Workspace session revoked server-side and cookie cleared.",
        timestamp=utc_now(),
    )


@router.get("/audit", response_model=WorkspaceAuditResponse)
async def get_workspace_audit(
    limit: int = 80,
    _admin: AuthenticatedUser = Depends(require_admin),
    store: DataStore = Depends(get_store),
) -> WorkspaceAuditResponse:
    rows = await store.list_workspace_audit_events(limit=min(max(limit, 1), 200))
    return WorkspaceAuditResponse(entries=[WorkspaceAuditEntry(**r) for r in rows])


@router.get("/me", response_model=AuthUserProfile)
async def get_me(
    current: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
) -> AuthUserProfile:
    team = await store.get_team(current.team_id)
    return AuthUserProfile(
        id=current.id,
        email=current.email,
        name=current.name,
        designation=current.designation,
        role=current.role,
        team_id=current.team_id,
        team_name=team["name"] if team else "",
        mfa_verified=current.mfa_verified,
        session_expires_at=current.expires_at,
    )
