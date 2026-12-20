"""Admin-only + Mandatory TOTP 2FA authentication router for the Observer Console.

Kept separate from app/routers/observer.py so telemetry endpoints maintain zero
references to user/ticket/message/storage modules.
"""

from __future__ import annotations

import hmac
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.config import Settings, get_settings
from app.db.base import DataStore, DuplicateEntityError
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
from app.schemas.observer import (
    ObserverAdminSignupRequest,
    ObserverMfaVerifyRequest,
    ObserverProfile,
    ObserverSessionResponse,
    ObserverStep1Request,
    ObserverStep1Response,
)
from app.security import (
    DUMMY_PASSWORD_HASH,
    AuthenticatedObserver,
    clear_observer_cookie,
    create_observer_mfa_challenge_token,
    create_observer_token,
    decode_observer_mfa_challenge_token,
    get_current_observer,
    hash_password,
    set_observer_cookie,
    utc_now,
    verify_password,
)

router = APIRouter(prefix="/api/observer/auth", tags=["observer-auth"])


def _client_meta(request: Request) -> tuple[str, str]:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    ip = forwarded or (request.client.host if request.client else "unknown")
    ua = request.headers.get("user-agent", "")[:240]
    return ip, ua


def _get_guard(request: Request) -> FailedAttemptGuard:
    return request.app.state.observer_auth_guard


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
        await store.append_observer_audit_event(
            event="observer_lockout_blocked",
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


@router.post("/step1", response_model=ObserverStep1Response)
async def observer_step1(
    body: ObserverStep1Request,
    request: Request,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> ObserverStep1Response:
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
        await store.append_observer_audit_event(
            event="observer_step1_failed",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Invalid admin credentials." + (f" Locked ({retry}s)." if retry else ""),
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
            detail="Invalid admin credentials.",
        )

    # Strictly enforce admin-only entry (member/lead accounts are permanently denied).
    if user.get("role") != "admin":
        retry = await guard.record_failure(keys)
        await store.append_observer_audit_event(
            event="observer_non_admin_denied",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail=f"Denied non-admin role '{user.get('role')}'.",
            timestamp=utc_now(),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied. Only workspace admins may enter the Observer Console.",
            headers={"Retry-After": str(retry)} if retry > 0 else None,
        )

    observer = await store.upsert_observer_for_admin(admin_user_id=user["id"], name=email)
    if not observer.get("totp_enabled", False):
        secret = generate_totp_secret()
        encrypted = encrypt_totp_secret(secret, settings)
        observer = await store.stage_observer_totp_secret(
            observer["id"], totp_secret_enc=encrypted
        )
        assert observer is not None
        uri = build_otpauth_uri(secret, email)
        qr_uri = render_qr_data_uri(uri)
        challenge_token, ttl = create_observer_mfa_challenge_token(
            observer, purpose="mfa_setup", settings=settings
        )
        await store.append_observer_audit_event(
            event="observer_mfa_setup_initiated",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=True,
            detail="Admin verified; awaiting initial TOTP enrollment.",
            timestamp=utc_now(),
        )
        return ObserverStep1Response(
            status="mfa_setup_required",
            challenge_token=challenge_token,
            expires_in=ttl,
            totp_secret=secret,
            otpauth_uri=uri,
            qr_data_uri=qr_uri,
        )

    challenge_token, ttl = create_observer_mfa_challenge_token(
        observer, purpose="mfa_verify", settings=settings
    )
    await store.append_observer_audit_event(
        event="observer_step1_passed",
        actor_hint=email,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="Admin password verified; awaiting 2FA code.",
        timestamp=utc_now(),
    )
    return ObserverStep1Response(
        status="mfa_required",
        challenge_token=challenge_token,
        expires_in=ttl,
    )


@router.post(
    "/signup",
    response_model=ObserverStep1Response,
    status_code=status.HTTP_201_CREATED,
)
async def observer_admin_signup(
    body: ObserverAdminSignupRequest,
    request: Request,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> ObserverStep1Response:
    """Invite-code gated admin signup that immediately mandates TOTP 2FA enrollment."""
    ip, ua = _client_meta(request)
    email = body.email.lower()
    guard = _get_guard(request)
    keys = [f"ip:{ip}", "admin_signup_global"]

    await _enforce_not_locked(
        guard=guard, keys=keys, store=store, actor_hint=email, ip=ip, ua=ua
    )

    expected_code = str(
        getattr(request.app.state, "admin_signup_code", "") or settings.admin_signup_code
    ).strip()
    if not expected_code:
        await store.append_observer_audit_event(
            event="observer_admin_signup_disabled",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Admin signup attempted while ADMIN_SIGNUP_CODE is unset.",
            timestamp=utc_now(),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin signup is disabled on this server (ADMIN_SIGNUP_CODE not configured).",
        )

    if not hmac.compare_digest(body.invite_code.strip(), expected_code):
        retry = await guard.record_failure(keys)
        await store.append_observer_audit_event(
            event="observer_admin_signup_failed",
            actor_hint=email,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Invalid admin invite code." + (f" Locked ({retry}s)." if retry else ""),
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
            detail="Invalid admin invite code.",
        )

    allowed_domains = settings.allowed_signup_domain_list
    if allowed_domains:
        domain = email.rsplit("@", 1)[-1].lower()
        if domain not in allowed_domains:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Admin signup restricted to approved email domains: {', '.join(allowed_domains)}",
            )

    pw_hash = hash_password(body.password)
    custom_team_name = (body.new_team_name or "").strip()
    try:
        if custom_team_name:
            if len(custom_team_name) < 2:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Team name must be at least 2 characters.",
                )
            _team, user = await store.create_team_and_user(
                team_name=custom_team_name,
                team_description=body.new_team_description or "Administration unit.",
                name=body.name,
                email=email,
                password_hash=pw_hash,
                designation=body.designation,
                role="admin",
            )
        else:
            existing_admin_team = await store.get_team_by_name("Administration")
            if existing_admin_team is None:
                all_teams = await store.list_teams()
                existing_admin_team = all_teams[0] if all_teams else None
            if existing_admin_team is None:
                _team, user = await store.create_team_and_user(
                    team_name="Administration",
                    team_description="Platform administration and security governance.",
                    name=body.name,
                    email=email,
                    password_hash=pw_hash,
                    designation=body.designation,
                    role="admin",
                )
            else:
                user = await store.create_user_and_increment_team(
                    name=body.name,
                    email=email,
                    password_hash=pw_hash,
                    designation=body.designation,
                    role="admin",
                    team_id=existing_admin_team["id"],
                )
    except DuplicateEntityError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    observer = await store.upsert_observer_for_admin(admin_user_id=user["id"], name=email)
    secret = generate_totp_secret()
    encrypted = encrypt_totp_secret(secret, settings)
    observer = await store.stage_observer_totp_secret(observer["id"], totp_secret_enc=encrypted)
    assert observer is not None
    uri = build_otpauth_uri(secret, email)
    qr_uri = render_qr_data_uri(uri)
    challenge_token, ttl = create_observer_mfa_challenge_token(
        observer, purpose="mfa_setup", settings=settings
    )
    await guard.reset(keys)
    await store.append_observer_audit_event(
        event="observer_admin_signup_success",
        actor_hint=email,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="Invite-code verified; admin account created, awaiting mandatory TOTP enrollment.",
        timestamp=utc_now(),
    )
    return ObserverStep1Response(
        status="mfa_setup_required",
        challenge_token=challenge_token,
        expires_in=ttl,
        totp_secret=secret,
        otpauth_uri=uri,
        qr_data_uri=qr_uri,
    )


async def _issue_observer_session(
    *,
    response: Response,
    observer: dict,
    admin_email: str,
    store: DataStore,
    settings: Settings,
) -> ObserverSessionResponse:
    now = utc_now()
    await store.update_observer_last_viewed(observer["id"], viewed_at=now)
    token, expires_in = create_observer_token(observer, settings)
    set_observer_cookie(response, token, expires_in, settings)
    return ObserverSessionResponse(
        expires_in=expires_in,
        observer=ObserverProfile(
            id=observer["id"],
            name=admin_email,
            scope="connections_metadata",
            mfa_verified=True,
            session_expires_at=now + timedelta(seconds=expires_in),
            last_viewed_at=now,
        ),
    )


@router.post("/enroll", response_model=ObserverSessionResponse)
async def observer_mfa_enroll(
    body: ObserverMfaVerifyRequest,
    request: Request,
    response: Response,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> ObserverSessionResponse:
    ip, ua = _client_meta(request)
    guard = _get_guard(request)
    payload = decode_observer_mfa_challenge_token(
        body.challenge_token, expected_purpose="mfa_setup", settings=settings
    )
    obs = await store.get_observer_by_id(str(payload["sub"]))
    admin = await store.get_user(str(payload["admin_user_id"]))
    actor_hint = admin["email"] if admin else "unknown"
    keys = [f"ip:{ip}", f"acct:{actor_hint}"]

    await _enforce_not_locked(
        guard=guard, keys=keys, store=store, actor_hint=actor_hint, ip=ip, ua=ua
    )

    if (
        obs is None
        or admin is None
        or admin.get("role") != "admin"
        or not obs.get("totp_secret_enc")
    ):
        await store.append_observer_audit_event(
            event="observer_mfa_enroll_denied",
            actor_hint=actor_hint,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Admin role revoked or missing staged MFA secret.",
            timestamp=utc_now(),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges or MFA setup state no longer valid.",
        )

    secret = decrypt_totp_secret(obs["totp_secret_enc"], settings)
    ok, matched_step = verify_totp_code(secret, body.code, last_used_step=None)
    if not ok or matched_step is None:
        retry = await guard.record_failure(keys)
        await store.append_observer_audit_event(
            event="observer_mfa_enroll_failed",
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

    updated = await store.activate_observer_totp(obs["id"], last_totp_step=matched_step)
    assert updated is not None
    await guard.reset(keys)
    await store.append_observer_audit_event(
        event="observer_mfa_enrolled",
        actor_hint=actor_hint,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="TOTP 2FA activated and HttpOnly Observer session issued.",
        timestamp=utc_now(),
    )
    return await _issue_observer_session(
        response=response,
        observer=updated,
        admin_email=admin["email"],
        store=store,
        settings=settings,
    )


@router.post("/verify", response_model=ObserverSessionResponse)
async def observer_mfa_verify(
    body: ObserverMfaVerifyRequest,
    request: Request,
    response: Response,
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> ObserverSessionResponse:
    ip, ua = _client_meta(request)
    guard = _get_guard(request)
    payload = decode_observer_mfa_challenge_token(
        body.challenge_token, expected_purpose="mfa_verify", settings=settings
    )
    obs = await store.get_observer_by_id(str(payload["sub"]))
    admin = await store.get_user(str(payload["admin_user_id"]))
    actor_hint = admin["email"] if admin else "unknown"
    keys = [f"ip:{ip}", f"acct:{actor_hint}"]

    await _enforce_not_locked(
        guard=guard, keys=keys, store=store, actor_hint=actor_hint, ip=ip, ua=ua
    )

    if (
        obs is None
        or admin is None
        or admin.get("role") != "admin"
        or not obs.get("totp_enabled", False)
        or not obs.get("totp_secret_enc")
    ):
        await store.append_observer_audit_event(
            event="observer_mfa_verify_denied",
            actor_hint=actor_hint,
            ip_address=ip,
            user_agent=ua,
            success=False,
            detail="Admin role revoked or MFA not enrolled.",
            timestamp=utc_now(),
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin observer privileges are not active.",
        )

    secret = decrypt_totp_secret(obs["totp_secret_enc"], settings)
    ok, matched_step = verify_totp_code(
        secret,
        body.code,
        last_used_step=obs.get("last_totp_step"),
    )
    if not ok or matched_step is None:
        retry = await guard.record_failure(keys)
        await store.append_observer_audit_event(
            event="observer_mfa_verify_failed",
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

    await store.record_observer_totp_step(obs["id"], last_totp_step=matched_step)
    await guard.reset(keys)
    await store.append_observer_audit_event(
        event="observer_login_success",
        actor_hint=actor_hint,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="Admin + TOTP 2FA verified; 15m HttpOnly Observer session issued.",
        timestamp=utc_now(),
    )
    return await _issue_observer_session(
        response=response,
        observer=obs,
        admin_email=admin["email"],
        store=store,
        settings=settings,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def observer_logout(
    request: Request,
    response: Response,
    current: AuthenticatedObserver = Depends(get_current_observer),
    store: DataStore = Depends(get_store),
    settings: Settings = Depends(get_settings),
) -> None:
    ip, ua = _client_meta(request)
    await store.bump_observer_token_version(current.id)
    clear_observer_cookie(response, settings)
    await store.append_observer_audit_event(
        event="observer_logout",
        actor_hint=current.name,
        ip_address=ip,
        user_agent=ua,
        success=True,
        detail="Observer session revoked server-side and cookie cleared.",
        timestamp=utc_now(),
    )
