"""Observation Plane router (/api/observer and /ws/observer).

Strictly isolated read-only telemetry interface accessible ONLY to admin-verified
MFA Observer sessions. Contains ZERO imports or access paths for content collections,
user PII, or blob storage.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from app.config import Settings, get_settings
from app.db.base import DataStore
from app.deps import get_store
from app.events.broker import PubSubBroker
from app.events.emitter import OBSERVER_CONNECTIONS_CHANNEL
from app.schemas.observer import (
    ConnectionEventPayload,
    ObserverAuditEntry,
    ObserverAuditResponse,
    ObserverEventsResponse,
    ObserverProfile,
    TimeWindow,
    TopologyResponse,
)
from app.security import (
    AuthenticatedObserver,
    get_current_observer,
    reject_write_on_observer,
    utc_now,
    validate_live_observer_session,
)
from app.services.observer_service import build_topology, fetch_sanitized_events

logger = logging.getLogger(__name__)

router = APIRouter(tags=["observer"])


def _origin_allowed(origin: str | None, settings: Settings) -> bool:
    if not origin:
        # Allow non-browser API/test clients with no Origin header; browsers always send Origin on WS.
        return not settings.is_prod
    allowed = {o.rstrip("/").lower() for o in settings.cors_origin_list}
    return origin.rstrip("/").lower() in allowed


@router.get("/api/observer/me", response_model=ObserverProfile)
async def observer_me(
    current: AuthenticatedObserver = Depends(get_current_observer),
    store: DataStore = Depends(get_store),
) -> ObserverProfile:
    now = utc_now()
    await store.update_observer_last_viewed(current.id, viewed_at=now)
    return ObserverProfile(
        id=current.id,
        name=current.name,
        scope="connections_metadata",
        mfa_verified=current.mfa_verified,
        session_expires_at=current.expires_at,
        last_viewed_at=now,
    )


@router.get("/api/observer/topology", response_model=TopologyResponse)
async def get_observer_topology(
    window: TimeWindow = Query(default="24h"),
    team_id: str | None = Query(default=None),
    _check_ro: None = Depends(reject_write_on_observer),
    current: AuthenticatedObserver = Depends(get_current_observer),
    store: DataStore = Depends(get_store),
) -> TopologyResponse:
    await store.update_observer_last_viewed(current.id, viewed_at=utc_now())
    return await build_topology(store, window=window, team_id=team_id)


@router.get("/api/observer/events", response_model=ObserverEventsResponse)
async def get_observer_events(
    window: TimeWindow = Query(default="24h"),
    team_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    _check_ro: None = Depends(reject_write_on_observer),
    _current: AuthenticatedObserver = Depends(get_current_observer),
    store: DataStore = Depends(get_store),
) -> ObserverEventsResponse:
    return await fetch_sanitized_events(store, window=window, team_id=team_id, limit=limit)


@router.get("/api/observer/audit", response_model=ObserverAuditResponse)
async def get_observer_audit(
    limit: int = Query(default=60, ge=1, le=200),
    _check_ro: None = Depends(reject_write_on_observer),
    _current: AuthenticatedObserver = Depends(get_current_observer),
    store: DataStore = Depends(get_store),
) -> ObserverAuditResponse:
    rows = await store.list_observer_audit_events(limit=limit)
    return ObserverAuditResponse(
        entries=[ObserverAuditEntry(**row) for row in rows]
    )


@router.api_route(
    "/api/observer/topology",
    methods=["POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
@router.api_route(
    "/api/observer/events",
    methods=["POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
@router.api_route(
    "/api/observer/audit",
    methods=["POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
async def block_observer_mutations() -> None:
    raise HTTPException(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        detail="Observation plane is strictly read-only.",
    )


@router.websocket("/ws/observer")
async def ws_observer_stream(websocket: WebSocket) -> None:
    settings: Settings = get_settings()
    origin = websocket.headers.get("origin")
    if not _origin_allowed(origin, settings):
        await websocket.close(code=4403, reason="Origin not permitted.")
        return

    await websocket.accept()
    broker: PubSubBroker = websocket.app.state.broker
    store: DataStore = websocket.app.state.store

    # Prefer HttpOnly SameSite=Strict cookie; fall back to first-frame auth for API/test clients.
    cookie_token = websocket.cookies.get(settings.observer_cookie_name)
    try:
        if cookie_token:
            observer = await validate_live_observer_session(cookie_token, store, settings)
        else:
            raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
            auth_msg = json.loads(raw_auth)
            if (
                not isinstance(auth_msg, dict)
                or auth_msg.get("type") != "auth"
                or not auth_msg.get("token")
            ):
                await websocket.send_json(
                    {"type": "error", "code": 401, "detail": "Expected auth frame."}
                )
                await websocket.close(code=4401)
                return
            observer = await validate_live_observer_session(
                str(auth_msg["token"]), store, settings
            )
    except HTTPException as exc:
        close_code = 4403 if exc.status_code == 403 else 4401
        await websocket.send_json({"type": "error", "code": exc.status_code, "detail": exc.detail})
        await websocket.close(code=close_code)
        return
    except (asyncio.TimeoutError, json.JSONDecodeError, WebSocketDisconnect):
        try:
            await websocket.close(code=4401)
        except Exception:
            pass
        return

    await store.update_observer_last_viewed(observer.id, viewed_at=utc_now())
    await websocket.send_json(
        {"type": "authenticated", "scope": "connections_metadata", "mfa_verified": True}
    )

    ready = asyncio.Event()

    async def _stream_out() -> None:
        async with broker.subscribe(OBSERVER_CONNECTIONS_CHANNEL) as queue:
            ready.set()
            while True:
                raw_event = await queue.get()
                sanitized = ConnectionEventPayload.model_validate_json(raw_event)
                await websocket.send_text(sanitized.model_dump_json())

    async def _drain_in() -> None:
        while True:
            raw = await websocket.receive_text()
            try:
                frame = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json(
                    {
                        "type": "error",
                        "code": 403,
                        "detail": "Observation channel is strictly read-only.",
                    }
                )
                continue
            if isinstance(frame, dict) and frame.get("type") == "ping":
                await websocket.send_json(
                    {"type": "pong", "ts": datetime.now(timezone.utc).isoformat()}
                )
            else:
                await websocket.send_json(
                    {
                        "type": "error",
                        "code": 403,
                        "detail": "Observation channel is strictly read-only.",
                    }
                )

    out_task = asyncio.create_task(_stream_out())
    await ready.wait()
    in_task = asyncio.create_task(_drain_in())
    try:
        done, pending = await asyncio.wait(
            {out_task, in_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        for task in done:
            exc = task.exception()
            if exc is not None and not isinstance(exc, WebSocketDisconnect):
                logger.debug("Observer WS ended: %s", exc)
    except WebSocketDisconnect:
        out_task.cancel()
        in_task.cancel()
