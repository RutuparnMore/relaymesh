"""Communication Plane ticketing, proof artifacts, messaging, and /ws/chat router."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)

from app.config import Settings, get_settings
from app.db.base import DataStore, EntityNotFoundError
from app.deps import get_blob_store, get_broker, get_emitter, get_store
from app.events.broker import PubSubBroker
from app.events.emitter import ConnectionEventEmitter
from app.schemas.messages import MessageCreateRequest, MessageResponse
from app.schemas.tickets import (
    TicketAssignRequest,
    TicketCreateRequest,
    TicketListResponse,
    TicketResponse,
    TicketType,
)
from app.security import (
    AuthenticatedUser,
    get_current_user,
    utc_now,
    validate_live_user_session,
)
from app.services.ticket_service import hydrate_ticket, hydrate_tickets
from app.storage.blobs import (
    INLINE_SAFE_MIME_TYPES,
    BlobStore,
    sanitize_and_validate_upload,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tickets"])


def _chat_channel(ticket_id: str) -> str:
    return f"chat:ticket:{ticket_id}"


def _can_participate(user: AuthenticatedUser, ticket: dict[str, Any]) -> bool:
    return (
        user.role == "admin"
        or user.team_id in {ticket["source_team_id"], ticket["target_team_id"]}
    )


def _can_resolve(user: AuthenticatedUser, ticket: dict[str, Any]) -> bool:
    return (
        user.role == "admin"
        or user.id == ticket["created_by"]
        or (ticket.get("assigned_to") is not None and user.id == ticket["assigned_to"])
        or user.team_id == ticket["target_team_id"]
    )


async def _serialize_message(store: DataStore, msg: dict[str, Any]) -> MessageResponse:
    sender = await store.get_user(msg["sender_id"])
    sender_team = await store.get_team(msg["sender_team_id"])
    return MessageResponse(
        id=msg["id"],
        ticket_id=msg["ticket_id"],
        sender_id=msg["sender_id"],
        sender_name=sender["name"] if sender else "",
        sender_team_id=msg["sender_team_id"],
        sender_team_name=sender_team["name"] if sender_team else "",
        content=msg["content"],
        sent_at=msg["sent_at"],
    )


async def _persist_and_broadcast_message(
    *,
    store: DataStore,
    broker: PubSubBroker,
    emitter: ConnectionEventEmitter,
    ticket: dict[str, Any],
    user: AuthenticatedUser,
    content: str,
) -> MessageResponse:
    now = utc_now()
    msg = await store.create_message(
        ticket_id=ticket["id"],
        sender_id=user.id,
        sender_team_id=user.team_id,
        content=content,
        sent_at=now,
    )
    response = await _serialize_message(store, msg)
    await broker.publish(
        _chat_channel(ticket["id"]),
        json.dumps({"type": "message", "data": response.model_dump(mode="json")}),
    )
    # Emit sanitized connection pulse (never includes message text or sender info!)
    edge_status = await store.touch_connection_activity(
        source_team_id=ticket["source_team_id"],
        target_team_id=ticket["target_team_id"],
        timestamp=now,
    )
    await emitter.emit(
        source_team_id=ticket["source_team_id"],
        target_team_id=ticket["target_team_id"],
        status="active" if edge_status == "active" else "idle",
        timestamp=now,
    )
    return response


@router.get("/api/tickets", response_model=TicketListResponse)
async def list_tickets(
    source_team_id: str | None = Query(default=None),
    target_team_id: str | None = Query(default=None),
    team_id: str | None = Query(default=None),
    ticket_type: TicketType | None = Query(default=None, alias="type"),
    resolved: bool | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    blob_store: BlobStore = Depends(get_blob_store),
) -> TicketListResponse:
    rows, total = await store.list_tickets(
        source_team_id=source_team_id,
        target_team_id=target_team_id,
        team_id=team_id,
        ticket_type=ticket_type,
        resolved=resolved,
        q=q,
        limit=limit,
        offset=offset,
    )
    items = await hydrate_tickets(store, blob_store, rows)
    return TicketListResponse(items=items, total=total, limit=limit, offset=offset)


@router.post("/api/tickets", response_model=TicketResponse, status_code=status.HTTP_201_CREATED)
async def create_ticket(
    body: TicketCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    blob_store: BlobStore = Depends(get_blob_store),
    emitter: ConnectionEventEmitter = Depends(get_emitter),
) -> TicketResponse:
    source_team_id = user.team_id
    if body.target_team_id == source_team_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cross-team tickets must target a different team than your own.",
        )
    if body.assigned_to:
        assignee = await store.get_user(body.assigned_to)
        if assignee is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assigned user not found.",
            )
    now = utc_now()
    try:
        ticket = await store.create_ticket_and_activate_connection(
            ticket_type=body.type,
            title=body.title,
            description=body.description,
            source_team_id=source_team_id,
            target_team_id=body.target_team_id,
            created_by=user.id,
            assigned_to=body.assigned_to,
            created_at=now,
        )
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    # Unidirectional sanitized telemetry event
    await emitter.emit(
        source_team_id=source_team_id,
        target_team_id=body.target_team_id,
        status="active",
        timestamp=now,
    )
    return await hydrate_ticket(store, blob_store, ticket)


@router.get("/api/tickets/{ticket_id}", response_model=TicketResponse)
async def get_ticket(
    ticket_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    blob_store: BlobStore = Depends(get_blob_store),
) -> TicketResponse:
    ticket = await store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    return await hydrate_ticket(store, blob_store, ticket)


@router.patch("/api/tickets/{ticket_id}/assign", response_model=TicketResponse)
async def assign_ticket(
    ticket_id: str,
    body: TicketAssignRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    blob_store: BlobStore = Depends(get_blob_store),
) -> TicketResponse:
    ticket = await store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    if not _can_participate(user, ticket):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only source/target team members or admins may assign tickets.",
        )
    if body.assigned_to:
        assignee = await store.get_user(body.assigned_to)
        if assignee is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Assigned user not found.",
            )
    updated = await store.assign_ticket(ticket_id, assigned_to=body.assigned_to)
    assert updated is not None
    return await hydrate_ticket(store, blob_store, updated)


@router.post("/api/tickets/{ticket_id}/proof", response_model=TicketResponse)
async def upload_proof(
    ticket_id: str,
    file: UploadFile = File(...),
    user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    blob_store: BlobStore = Depends(get_blob_store),
    settings: Settings = Depends(get_settings),
) -> TicketResponse:
    ticket = await store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    if not _can_participate(user, ticket):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only source/target team members or admins may upload proof assets.",
        )
    max_bytes = settings.max_upload_bytes
    data = await file.read(max_bytes + 1)
    safe_name, content_type = sanitize_and_validate_upload(
        file.filename or "artifact.txt",
        file.content_type,
        len(data),
        max_bytes,
    )
    stored = await blob_store.put_proof(
        ticket_id=ticket_id,
        filename=safe_name,
        content_type=content_type,
        data=data,
    )
    asset_meta = {
        "key": stored.key,
        "filename": stored.filename,
        "content_type": stored.content_type,
        "size_bytes": stored.size_bytes,
        "uploaded_by": user.id,
        "uploaded_at": utc_now(),
    }
    updated = await store.add_proof_to_ticket(
        ticket_id,
        proof_key=stored.key,
        asset_meta=asset_meta,
    )
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    return await hydrate_ticket(store, blob_store, updated)


@router.post("/api/tickets/{ticket_id}/resolve", response_model=TicketResponse)
async def resolve_ticket(
    ticket_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    blob_store: BlobStore = Depends(get_blob_store),
    emitter: ConnectionEventEmitter = Depends(get_emitter),
) -> TicketResponse:
    ticket = await store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    if not _can_resolve(user, ticket):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the ticket author, assignee, target team members, or admins may resolve this ticket.",
        )
    if ticket["resolved"]:
        return await hydrate_ticket(store, blob_store, ticket)
    if not ticket.get("proof"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one verification proof artifact must be uploaded before resolving this ticket.",
        )
    now = utc_now()
    updated, new_status = await store.resolve_ticket_and_update_connection(
        ticket_id,
        resolved_by=user.id,
        resolved_at=now,
    )
    await emitter.emit(
        source_team_id=updated["source_team_id"],
        target_team_id=updated["target_team_id"],
        status="active" if new_status == "active" else "idle",
        timestamp=now,
    )
    return await hydrate_ticket(store, blob_store, updated)


@router.post("/api/tickets/{ticket_id}/reopen", response_model=TicketResponse)
async def reopen_ticket(
    ticket_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    blob_store: BlobStore = Depends(get_blob_store),
    emitter: ConnectionEventEmitter = Depends(get_emitter),
) -> TicketResponse:
    ticket = await store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    if not _can_resolve(user, ticket):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to reopen this ticket.",
        )
    if not ticket["resolved"]:
        return await hydrate_ticket(store, blob_store, ticket)
    now = utc_now()
    updated, _new_status = await store.reopen_ticket_and_activate_connection(
        ticket_id,
        reopened_at=now,
    )
    await emitter.emit(
        source_team_id=updated["source_team_id"],
        target_team_id=updated["target_team_id"],
        status="active",
        timestamp=now,
    )
    return await hydrate_ticket(store, blob_store, updated)


@router.get("/api/tickets/{ticket_id}/messages", response_model=list[MessageResponse])
async def list_messages(
    ticket_id: str,
    limit: int = Query(default=200, ge=1, le=500),
    user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
) -> list[MessageResponse]:
    ticket = await store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    if not _can_participate(user, ticket):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only source/target team members or admins may read this ticket thread.",
        )
    rows = await store.list_messages(ticket_id, limit=limit)
    teams = await store.list_teams()
    users = await store.list_users()
    team_names = {t["id"]: t["name"] for t in teams}
    user_names = {u["id"]: u["name"] for u in users}
    return [
        MessageResponse(
            id=m["id"],
            ticket_id=m["ticket_id"],
            sender_id=m["sender_id"],
            sender_name=user_names.get(m["sender_id"], ""),
            sender_team_id=m["sender_team_id"],
            sender_team_name=team_names.get(m["sender_team_id"], ""),
            content=m["content"],
            sent_at=m["sent_at"],
        )
        for m in rows
    ]


@router.post(
    "/api/tickets/{ticket_id}/messages",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_message(
    ticket_id: str,
    body: MessageCreateRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
    broker: PubSubBroker = Depends(get_broker),
    emitter: ConnectionEventEmitter = Depends(get_emitter),
) -> MessageResponse:
    ticket = await store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    if not _can_participate(user, ticket):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only source/target team members or admins may post in this ticket thread.",
        )
    return await _persist_and_broadcast_message(
        store=store,
        broker=broker,
        emitter=emitter,
        ticket=ticket,
        user=user,
        content=body.content,
    )


@router.get("/api/files/proof")
async def download_local_proof(
    key: str = Query(..., min_length=1),
    sig: str = Query(..., min_length=1),
    name: str | None = Query(default=None),
    blob_store: BlobStore = Depends(get_blob_store),
) -> Response:
    data, mime = await blob_store.read_local_object(key, sig)
    safe_name = Path(name or key).name.replace('"', "")
    disposition = "inline" if mime in INLINE_SAFE_MIME_TYPES else "attachment"
    return Response(
        content=data,
        media_type=mime,
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )


def _origin_allowed(origin: str | None, settings: Settings) -> bool:
    if not origin:
        return not settings.is_prod
    allowed = {o.rstrip("/").lower() for o in settings.cors_origin_list}
    return origin.rstrip("/").lower() in allowed


async def _handle_chat_websocket(websocket: WebSocket, initial_ticket_id: str | None = None) -> None:
    settings: Settings = get_settings()
    if not _origin_allowed(websocket.headers.get("origin"), settings):
        await websocket.close(code=4403, reason="Origin not permitted.")
        return

    await websocket.accept()
    store: DataStore = websocket.app.state.store
    broker: PubSubBroker = websocket.app.state.broker
    emitter: ConnectionEventEmitter = websocket.app.state.emitter

    # Prefer HttpOnly SameSite=Strict cookie; fall back to first-frame auth for API/test clients.
    cookie_token = websocket.cookies.get(settings.user_cookie_name)
    try:
        if cookie_token:
            user = await validate_live_user_session(cookie_token, store, settings)
        else:
            raw_auth = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
            auth_msg = json.loads(raw_auth)
            if not isinstance(auth_msg, dict) or auth_msg.get("type") != "auth" or not auth_msg.get("token"):
                await websocket.send_json({"type": "error", "code": 401, "detail": "Expected auth frame."})
                await websocket.close(code=4401)
                return
            user = await validate_live_user_session(str(auth_msg["token"]), store, settings)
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

    await websocket.send_json({"type": "authenticated", "user_id": user.id, "mfa_verified": True})

    current_ticket_id: str | None = None
    forward_task: asyncio.Task | None = None

    async def _stop_forwarder() -> None:
        nonlocal forward_task
        if forward_task is not None:
            forward_task.cancel()
            try:
                await forward_task
            except asyncio.CancelledError:
                pass
            forward_task = None

    async def _subscribe_to(ticket_id: str) -> dict[str, Any] | None:
        nonlocal current_ticket_id, forward_task
        ticket = await store.get_ticket(ticket_id)
        if ticket is None:
            await websocket.send_json({"type": "error", "code": 404, "detail": "Ticket not found."})
            return None
        if not _can_participate(user, ticket):
            await websocket.send_json(
                {"type": "error", "code": 403, "detail": "Forbidden for this ticket thread."}
            )
            return None
        await _stop_forwarder()
        current_ticket_id = ticket_id
        ready = asyncio.Event()

        async def _forward_loop() -> None:
            async with broker.subscribe(_chat_channel(ticket_id)) as queue:
                ready.set()
                while True:
                    payload = await queue.get()
                    await websocket.send_text(payload)

        forward_task = asyncio.create_task(_forward_loop())
        await ready.wait()
        await websocket.send_json({"type": "subscribed", "ticket_id": ticket_id})
        return ticket

    try:
        if initial_ticket_id:
            await _subscribe_to(initial_ticket_id)

        while True:
            raw = await websocket.receive_text()
            try:
                frame = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "code": 400, "detail": "Invalid JSON."})
                continue
            if not isinstance(frame, dict):
                continue
            msg_type = frame.get("type")
            if msg_type == "ping":
                await websocket.send_json(
                    {"type": "pong", "ts": datetime.now(timezone.utc).isoformat()}
                )
            elif msg_type == "subscribe":
                tid = str(frame.get("ticket_id", "")).strip()
                if tid:
                    await _subscribe_to(tid)
            elif msg_type == "message":
                tid = str(frame.get("ticket_id") or current_ticket_id or "").strip()
                content = str(frame.get("content", "")).strip()
                if not tid or not content:
                    await websocket.send_json(
                        {"type": "error", "code": 422, "detail": "ticket_id and content required."}
                    )
                    continue
                if len(content) > 4000:
                    await websocket.send_json(
                        {"type": "error", "code": 422, "detail": "Message too long (max 4000 chars)."}
                    )
                    continue
                ticket = await store.get_ticket(tid)
                if ticket is None or not _can_participate(user, ticket):
                    await websocket.send_json(
                        {"type": "error", "code": 403, "detail": "Cannot post to this ticket."}
                    )
                    continue
                await _persist_and_broadcast_message(
                    store=store,
                    broker=broker,
                    emitter=emitter,
                    ticket=ticket,
                    user=user,
                    content=content,
                )
            else:
                await websocket.send_json(
                    {"type": "error", "code": 400, "detail": f"Unsupported frame type: {msg_type}"}
                )
    except WebSocketDisconnect:
        pass
    except Exception as exc:  # pragma: no cover
        logger.debug("Chat WS closed with error: %s", exc)
    finally:
        await _stop_forwarder()


@router.websocket("/ws/chat")
async def ws_chat_root(websocket: WebSocket) -> None:
    await _handle_chat_websocket(websocket, initial_ticket_id=None)


@router.websocket("/ws/chat/{ticket_id}")
async def ws_chat_ticket(websocket: WebSocket, ticket_id: str) -> None:
    await _handle_chat_websocket(websocket, initial_ticket_id=ticket_id)
