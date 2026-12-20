"""Local-dev in-memory DataStore mirroring MongoDB semantics, IDs, locks, and projections."""

from __future__ import annotations

import asyncio
import copy
import logging
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId

from app.db.base import DataStore, DuplicateEntityError, EntityNotFoundError

logger = logging.getLogger(__name__)


def _new_id() -> str:
    return str(ObjectId())


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _upsert_team_connection(
    team: dict[str, Any],
    *,
    peer_team_id: str,
    delta_active: int,
    delta_total: int,
    timestamp: datetime,
    active_count_override: int | None = None,
) -> str:
    ts = _ensure_utc(timestamp)
    conns: list[dict[str, Any]] = team.setdefault("connections", [])
    entry = next((c for c in conns if c["team_id"] == peer_team_id), None)
    if entry is None:
        active_count = active_count_override if active_count_override is not None else max(0, delta_active)
        total_count = max(0, delta_total)
        status = "active" if active_count > 0 else "idle"
        entry = {
            "team_id": peer_team_id,
            "status": status,
            "active_ticket_count": active_count,
            "total_ticket_count": total_count,
            "last_activity_at": ts,
        }
        conns.append(entry)
    else:
        if active_count_override is not None:
            entry["active_ticket_count"] = max(0, active_count_override)
        else:
            entry["active_ticket_count"] = max(0, entry["active_ticket_count"] + delta_active)
        entry["total_ticket_count"] = max(0, entry["total_ticket_count"] + delta_total)
        entry["status"] = "active" if entry["active_ticket_count"] > 0 else "idle"
        entry["last_activity_at"] = ts
    return str(entry["status"])


class InMemoryDataStore(DataStore):
    mode = "memory"
    supports_transactions = True  # atomic via single asyncio lock

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._teams: dict[str, dict[str, Any]] = {}
        self._users: dict[str, dict[str, Any]] = {}
        self._tickets: dict[str, dict[str, Any]] = {}
        self._messages: dict[str, dict[str, Any]] = {}
        self._observers: dict[str, dict[str, Any]] = {}
        self._observer_audit_log: list[dict[str, Any]] = []
        self._workspace_audit_log: list[dict[str, Any]] = []
        self._connection_events: list[dict[str, Any]] = []

    async def connect(self) -> None:
        logger.info("DataStore initialized in local in-memory mode (ACID lock semantics).")

    async def close(self) -> None:
        pass

    def _pair_open_count(self, team_a: str, team_b: str) -> int:
        return sum(
            1
            for t in self._tickets.values()
            if not t["resolved"]
            and {t["source_team_id"], t["target_team_id"]} == {team_a, team_b}
        )

    # ---- Teams ----
    async def list_teams(self) -> list[dict[str, Any]]:
        async with self._lock:
            return [copy.deepcopy(t) for t in sorted(self._teams.values(), key=lambda x: x["name"].lower())]

    async def get_team(self, team_id: str) -> dict[str, Any] | None:
        async with self._lock:
            t = self._teams.get(team_id)
            return copy.deepcopy(t) if t else None

    async def get_team_by_name(self, name: str) -> dict[str, Any] | None:
        async with self._lock:
            target = name.strip().lower()
            for t in self._teams.values():
                if t["name"].strip().lower() == target:
                    return copy.deepcopy(t)
            return None

    async def create_team(self, *, name: str, description: str) -> dict[str, Any]:
        async with self._lock:
            norm = name.strip().lower()
            if any(t["name"].strip().lower() == norm for t in self._teams.values()):
                raise DuplicateEntityError(f"Team '{name}' already exists.")
            team = {
                "id": _new_id(),
                "name": name.strip(),
                "description": description.strip(),
                "member_count": 0,
                "connections": [],
            }
            self._teams[team["id"]] = team
            return copy.deepcopy(team)

    async def update_team(
        self, team_id: str, *, name: str | None = None, description: str | None = None
    ) -> dict[str, Any] | None:
        async with self._lock:
            team = self._teams.get(team_id)
            if team is None:
                return None
            if name is not None:
                norm = name.strip().lower()
                if any(
                    tid != team_id and t["name"].strip().lower() == norm
                    for tid, t in self._teams.items()
                ):
                    raise DuplicateEntityError(f"Team '{name}' already exists.")
                team["name"] = name.strip()
            if description is not None:
                team["description"] = description.strip()
            return copy.deepcopy(team)

    # ---- Users ----
    async def list_users(self, *, team_id: str | None = None) -> list[dict[str, Any]]:
        async with self._lock:
            items = list(self._users.values())
            if team_id:
                items = [u for u in items if u["team_id"] == team_id]
            return [copy.deepcopy(u) for u in sorted(items, key=lambda x: x["name"].lower())]

    async def get_user(self, user_id: str) -> dict[str, Any] | None:
        async with self._lock:
            u = self._users.get(user_id)
            return copy.deepcopy(u) if u else None

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        async with self._lock:
            norm = email.strip().lower()
            for u in self._users.values():
                if u["email"].lower() == norm:
                    return copy.deepcopy(u)
            return None

    async def create_user_and_increment_team(
        self,
        *,
        name: str,
        email: str,
        password_hash: str,
        designation: str,
        role: str,
        team_id: str,
    ) -> dict[str, Any]:
        async with self._lock:
            if team_id not in self._teams:
                raise EntityNotFoundError("Team not found.")
            norm = email.strip().lower()
            if any(u["email"].lower() == norm for u in self._users.values()):
                raise DuplicateEntityError(f"User email '{email}' already exists.")
            user = {
                "id": _new_id(),
                "name": name.strip(),
                "email": norm,
                "password_hash": password_hash,
                "designation": designation.strip(),
                "role": role,
                "team_id": team_id,
                "totp_secret_enc": None,
                "totp_enabled": False,
                "last_totp_step": None,
                "token_version": 1,
            }
            self._users[user["id"]] = user
            self._teams[team_id]["member_count"] += 1
            return copy.deepcopy(user)

    async def create_team_and_user(
        self,
        *,
        team_name: str,
        team_description: str,
        name: str,
        email: str,
        password_hash: str,
        designation: str,
        role: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        async with self._lock:
            norm_team = team_name.strip().lower()
            if any(t["name"].strip().lower() == norm_team for t in self._teams.values()):
                raise DuplicateEntityError(f"Team '{team_name}' already exists.")
            norm_email = email.strip().lower()
            if any(u["email"].lower() == norm_email for u in self._users.values()):
                raise DuplicateEntityError(f"User email '{email}' already exists.")
            team = {
                "id": _new_id(),
                "name": team_name.strip(),
                "description": team_description.strip(),
                "member_count": 1,
                "connections": [],
            }
            user = {
                "id": _new_id(),
                "name": name.strip(),
                "email": norm_email,
                "password_hash": password_hash,
                "designation": designation.strip(),
                "role": role,
                "team_id": team["id"],
                "totp_secret_enc": None,
                "totp_enabled": False,
                "last_totp_step": None,
                "token_version": 1,
            }
            self._teams[team["id"]] = team
            self._users[user["id"]] = user
            return copy.deepcopy(team), copy.deepcopy(user)

    async def stage_user_totp_secret(
        self, user_id: str, *, totp_secret_enc: str
    ) -> dict[str, Any] | None:
        async with self._lock:
            user = self._users.get(user_id)
            if user is None:
                return None
            user["totp_secret_enc"] = totp_secret_enc
            user["totp_enabled"] = False
            user["last_totp_step"] = None
            return copy.deepcopy(user)

    async def activate_user_totp(
        self, user_id: str, *, last_totp_step: int
    ) -> dict[str, Any] | None:
        async with self._lock:
            user = self._users.get(user_id)
            if user is None:
                return None
            user["totp_enabled"] = True
            user["last_totp_step"] = int(last_totp_step)
            user["token_version"] = int(user.get("token_version", 1)) + 1
            return copy.deepcopy(user)

    async def record_user_totp_step(
        self, user_id: str, *, last_totp_step: int
    ) -> None:
        async with self._lock:
            user = self._users.get(user_id)
            if user is not None:
                user["last_totp_step"] = int(last_totp_step)

    async def bump_user_token_version(self, user_id: str) -> None:
        async with self._lock:
            user = self._users.get(user_id)
            if user is not None:
                user["token_version"] = int(user.get("token_version", 1)) + 1

    async def append_workspace_audit_event(
        self,
        *,
        event: str,
        actor_hint: str,
        ip_address: str,
        user_agent: str,
        success: bool,
        detail: str,
        timestamp: datetime,
    ) -> None:
        async with self._lock:
            self._workspace_audit_log.append(
                {
                    "event": event,
                    "actor_hint": actor_hint[:160],
                    "ip_address": ip_address[:64],
                    "user_agent": user_agent[:240],
                    "success": bool(success),
                    "detail": detail[:240],
                    "timestamp": _ensure_utc(timestamp),
                }
            )
            if len(self._workspace_audit_log) > 2000:
                self._workspace_audit_log = self._workspace_audit_log[-2000:]

    async def list_workspace_audit_events(self, *, limit: int = 100) -> list[dict[str, Any]]:
        async with self._lock:
            rows = sorted(
                self._workspace_audit_log, key=lambda e: e["timestamp"], reverse=True
            )
            return [copy.deepcopy(r) for r in rows[:limit]]

    async def update_user_and_rebalance_teams(
        self,
        user_id: str,
        *,
        name: str | None = None,
        designation: str | None = None,
        role: str | None = None,
        team_id: str | None = None,
    ) -> dict[str, Any] | None:
        async with self._lock:
            user = self._users.get(user_id)
            if user is None:
                return None
            if team_id is not None and team_id != user["team_id"]:
                if team_id not in self._teams:
                    raise EntityNotFoundError("Target team not found.")
                old_team = self._teams.get(user["team_id"])
                if old_team is not None:
                    old_team["member_count"] = max(0, old_team["member_count"] - 1)
                self._teams[team_id]["member_count"] += 1
                user["team_id"] = team_id
            if name is not None:
                user["name"] = name.strip()
            if designation is not None:
                user["designation"] = designation.strip()
            if role is not None:
                user["role"] = role
            return copy.deepcopy(user)

    async def delete_user_and_decrement_team(self, user_id: str) -> bool:
        async with self._lock:
            user = self._users.pop(user_id, None)
            if user is None:
                return False
            team = self._teams.get(user["team_id"])
            if team is not None:
                team["member_count"] = max(0, team["member_count"] - 1)
            return True

    # ---- Tickets ----
    async def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        async with self._lock:
            t = self._tickets.get(ticket_id)
            return copy.deepcopy(t) if t else None

    async def list_tickets(
        self,
        *,
        source_team_id: str | None = None,
        target_team_id: str | None = None,
        team_id: str | None = None,
        ticket_type: str | None = None,
        resolved: bool | None = None,
        q: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict[str, Any]], int]:
        async with self._lock:
            items = list(self._tickets.values())
            if source_team_id:
                items = [t for t in items if t["source_team_id"] == source_team_id]
            if target_team_id:
                items = [t for t in items if t["target_team_id"] == target_team_id]
            if team_id:
                items = [
                    t
                    for t in items
                    if t["source_team_id"] == team_id or t["target_team_id"] == team_id
                ]
            if ticket_type:
                items = [t for t in items if t["type"] == ticket_type]
            if resolved is not None:
                items = [t for t in items if t["resolved"] is resolved]
            if q:
                needle = q.strip().lower()
                items = [
                    t
                    for t in items
                    if needle in t["title"].lower() or needle in t["description"].lower()
                ]
            items.sort(key=lambda x: x["created_at"], reverse=True)
            total = len(items)
            page = items[offset : offset + limit]
            return [copy.deepcopy(t) for t in page], total

    async def create_ticket_and_activate_connection(
        self,
        *,
        ticket_type: str,
        title: str,
        description: str,
        source_team_id: str,
        target_team_id: str,
        created_by: str,
        assigned_to: str | None,
        created_at: datetime,
    ) -> dict[str, Any]:
        async with self._lock:
            src = self._teams.get(source_team_id)
            tgt = self._teams.get(target_team_id)
            if src is None or tgt is None:
                raise EntityNotFoundError("Source or target team not found.")
            ts = _ensure_utc(created_at)
            ticket = {
                "id": _new_id(),
                "type": ticket_type,
                "title": title.strip(),
                "description": description.strip(),
                "resolved": False,
                "created_at": ts,
                "created_by": created_by,
                "assigned_to": assigned_to,
                "resolved_at": None,
                "resolved_by": None,
                "proof": [],
                "proof_assets_meta": [],
                "source_team_id": source_team_id,
                "target_team_id": target_team_id,
            }
            self._tickets[ticket["id"]] = ticket
            open_count = self._pair_open_count(source_team_id, target_team_id)
            _upsert_team_connection(
                src,
                peer_team_id=target_team_id,
                delta_active=1,
                delta_total=1,
                timestamp=ts,
                active_count_override=open_count,
            )
            _upsert_team_connection(
                tgt,
                peer_team_id=source_team_id,
                delta_active=1,
                delta_total=1,
                timestamp=ts,
                active_count_override=open_count,
            )
            self._connection_events.append(
                {
                    "source_team_id": source_team_id,
                    "target_team_id": target_team_id,
                    "status": "active",
                    "timestamp": ts,
                }
            )
            return copy.deepcopy(ticket)

    async def add_proof_to_ticket(
        self,
        ticket_id: str,
        *,
        proof_key: str,
        asset_meta: dict[str, Any],
    ) -> dict[str, Any] | None:
        async with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None:
                return None
            ticket["proof"].append(proof_key)
            ticket["proof_assets_meta"].append(copy.deepcopy(asset_meta))
            return copy.deepcopy(ticket)

    async def assign_ticket(
        self, ticket_id: str, *, assigned_to: str | None
    ) -> dict[str, Any] | None:
        async with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None:
                return None
            ticket["assigned_to"] = assigned_to
            return copy.deepcopy(ticket)

    async def resolve_ticket_and_update_connection(
        self,
        ticket_id: str,
        *,
        resolved_by: str,
        resolved_at: datetime,
    ) -> tuple[dict[str, Any], str]:
        async with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None:
                raise EntityNotFoundError("Ticket not found.")
            ts = _ensure_utc(resolved_at)
            ticket["resolved"] = True
            ticket["resolved_by"] = resolved_by
            ticket["resolved_at"] = ts

            src_id = ticket["source_team_id"]
            tgt_id = ticket["target_team_id"]
            open_count = self._pair_open_count(src_id, tgt_id)
            new_status = "active" if open_count > 0 else "idle"

            src = self._teams.get(src_id)
            tgt = self._teams.get(tgt_id)
            if src is not None:
                _upsert_team_connection(
                    src,
                    peer_team_id=tgt_id,
                    delta_active=0,
                    delta_total=0,
                    timestamp=ts,
                    active_count_override=open_count,
                )
            if tgt is not None:
                _upsert_team_connection(
                    tgt,
                    peer_team_id=src_id,
                    delta_active=0,
                    delta_total=0,
                    timestamp=ts,
                    active_count_override=open_count,
                )
            self._connection_events.append(
                {
                    "source_team_id": src_id,
                    "target_team_id": tgt_id,
                    "status": new_status,
                    "timestamp": ts,
                }
            )
            return copy.deepcopy(ticket), new_status

    async def reopen_ticket_and_activate_connection(
        self,
        ticket_id: str,
        *,
        reopened_at: datetime,
    ) -> tuple[dict[str, Any], str]:
        async with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None:
                raise EntityNotFoundError("Ticket not found.")
            ts = _ensure_utc(reopened_at)
            ticket["resolved"] = False
            ticket["resolved_by"] = None
            ticket["resolved_at"] = None

            src_id = ticket["source_team_id"]
            tgt_id = ticket["target_team_id"]
            open_count = self._pair_open_count(src_id, tgt_id)
            src = self._teams.get(src_id)
            tgt = self._teams.get(tgt_id)
            if src is not None:
                _upsert_team_connection(
                    src,
                    peer_team_id=tgt_id,
                    delta_active=0,
                    delta_total=0,
                    timestamp=ts,
                    active_count_override=open_count,
                )
            if tgt is not None:
                _upsert_team_connection(
                    tgt,
                    peer_team_id=src_id,
                    delta_active=0,
                    delta_total=0,
                    timestamp=ts,
                    active_count_override=open_count,
                )
            self._connection_events.append(
                {
                    "source_team_id": src_id,
                    "target_team_id": tgt_id,
                    "status": "active",
                    "timestamp": ts,
                }
            )
            return copy.deepcopy(ticket), "active"

    async def touch_connection_activity(
        self,
        *,
        source_team_id: str,
        target_team_id: str,
        timestamp: datetime,
    ) -> str:
        async with self._lock:
            ts = _ensure_utc(timestamp)
            open_count = self._pair_open_count(source_team_id, target_team_id)
            status = "active" if open_count > 0 else "idle"
            src = self._teams.get(source_team_id)
            tgt = self._teams.get(target_team_id)
            if src is not None:
                _upsert_team_connection(
                    src,
                    peer_team_id=target_team_id,
                    delta_active=0,
                    delta_total=0,
                    timestamp=ts,
                    active_count_override=open_count,
                )
            if tgt is not None:
                _upsert_team_connection(
                    tgt,
                    peer_team_id=source_team_id,
                    delta_active=0,
                    delta_total=0,
                    timestamp=ts,
                    active_count_override=open_count,
                )
            self._connection_events.append(
                {
                    "source_team_id": source_team_id,
                    "target_team_id": target_team_id,
                    "status": status,
                    "timestamp": ts,
                }
            )
            return status

    # ---- Messages ----
    async def list_messages(self, ticket_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        async with self._lock:
            items = [m for m in self._messages.values() if m["ticket_id"] == ticket_id]
            items.sort(key=lambda x: x["sent_at"])
            return [copy.deepcopy(m) for m in items[-limit:]]

    async def create_message(
        self,
        *,
        ticket_id: str,
        sender_id: str,
        sender_team_id: str,
        content: str,
        sent_at: datetime,
    ) -> dict[str, Any]:
        async with self._lock:
            if ticket_id not in self._tickets:
                raise EntityNotFoundError("Ticket not found.")
            msg = {
                "id": _new_id(),
                "ticket_id": ticket_id,
                "sender_id": sender_id,
                "sender_team_id": sender_team_id,
                "content": content,
                "sent_at": _ensure_utc(sent_at),
            }
            self._messages[msg["id"]] = msg
            return copy.deepcopy(msg)

    # ---- Observers (isolated admin-bound entity) ----
    async def get_observer_by_id(self, observer_id: str) -> dict[str, Any] | None:
        async with self._lock:
            obs = self._observers.get(observer_id)
            return copy.deepcopy(obs) if obs else None

    async def get_observer_by_name(self, name: str) -> dict[str, Any] | None:
        async with self._lock:
            norm = name.strip().lower()
            for obs in self._observers.values():
                if obs["name"].strip().lower() == norm:
                    return copy.deepcopy(obs)
            return None

    async def get_observer_by_admin_user_id(self, admin_user_id: str) -> dict[str, Any] | None:
        async with self._lock:
            for obs in self._observers.values():
                if obs.get("admin_user_id") == admin_user_id:
                    return copy.deepcopy(obs)
            return None

    async def upsert_observer_for_admin(
        self, *, admin_user_id: str, name: str
    ) -> dict[str, Any]:
        async with self._lock:
            norm = name.strip().lower()
            for obs in self._observers.values():
                if obs.get("admin_user_id") == admin_user_id:
                    obs["name"] = norm
                    obs["is_active"] = True
                    return copy.deepcopy(obs)
            obs = {
                "id": _new_id(),
                "admin_user_id": admin_user_id,
                "name": norm,
                "scope": "connections_metadata",
                "totp_secret_enc": None,
                "totp_enabled": False,
                "last_totp_step": None,
                "token_version": 1,
                "is_active": True,
                "last_viewed_at": None,
            }
            self._observers[obs["id"]] = obs
            return copy.deepcopy(obs)

    async def stage_observer_totp_secret(
        self, observer_id: str, *, totp_secret_enc: str
    ) -> dict[str, Any] | None:
        async with self._lock:
            obs = self._observers.get(observer_id)
            if obs is None:
                return None
            obs["totp_secret_enc"] = totp_secret_enc
            obs["totp_enabled"] = False
            obs["last_totp_step"] = None
            return copy.deepcopy(obs)

    async def activate_observer_totp(
        self, observer_id: str, *, last_totp_step: int
    ) -> dict[str, Any] | None:
        async with self._lock:
            obs = self._observers.get(observer_id)
            if obs is None:
                return None
            obs["totp_enabled"] = True
            obs["last_totp_step"] = int(last_totp_step)
            obs["token_version"] = int(obs.get("token_version", 1)) + 1
            return copy.deepcopy(obs)

    async def record_observer_totp_step(
        self, observer_id: str, *, last_totp_step: int
    ) -> None:
        async with self._lock:
            obs = self._observers.get(observer_id)
            if obs is not None:
                obs["last_totp_step"] = int(last_totp_step)

    async def bump_observer_token_version(self, observer_id: str) -> None:
        async with self._lock:
            obs = self._observers.get(observer_id)
            if obs is not None:
                obs["token_version"] = int(obs.get("token_version", 1)) + 1

    async def revoke_observer_sessions_for_admin(self, admin_user_id: str) -> None:
        async with self._lock:
            for obs in self._observers.values():
                if obs.get("admin_user_id") == admin_user_id:
                    obs["is_active"] = False
                    obs["token_version"] = int(obs.get("token_version", 1)) + 1

    async def update_observer_last_viewed(
        self, observer_id: str, *, viewed_at: datetime
    ) -> None:
        async with self._lock:
            obs = self._observers.get(observer_id)
            if obs is not None:
                obs["last_viewed_at"] = _ensure_utc(viewed_at)

    async def append_observer_audit_event(
        self,
        *,
        event: str,
        actor_hint: str,
        ip_address: str,
        user_agent: str,
        success: bool,
        detail: str,
        timestamp: datetime,
    ) -> None:
        async with self._lock:
            self._observer_audit_log.append(
                {
                    "event": event,
                    "actor_hint": actor_hint[:160],
                    "ip_address": ip_address[:64],
                    "user_agent": user_agent[:240],
                    "success": bool(success),
                    "detail": detail[:240],
                    "timestamp": _ensure_utc(timestamp),
                }
            )
            if len(self._observer_audit_log) > 2000:
                self._observer_audit_log = self._observer_audit_log[-2000:]

    async def list_observer_audit_events(self, *, limit: int = 100) -> list[dict[str, Any]]:
        async with self._lock:
            rows = sorted(
                self._observer_audit_log, key=lambda e: e["timestamp"], reverse=True
            )
            return [copy.deepcopy(r) for r in rows[:limit]]

    # ---- Strictly scrubbed Observation Plane projections ----
    async def get_observer_team_projections(self) -> list[dict[str, Any]]:
        async with self._lock:
            result: list[dict[str, Any]] = []
            for t in sorted(self._teams.values(), key=lambda x: x["name"].lower()):
                projected_conns = [
                    {
                        "team_id": str(c["team_id"]),
                        "status": c["status"],
                        "active_ticket_count": int(c["active_ticket_count"]),
                        "total_ticket_count": int(c["total_ticket_count"]),
                        "last_activity_at": _ensure_utc(c["last_activity_at"]),
                    }
                    for c in t.get("connections", [])
                ]
                result.append(
                    {
                        "id": str(t["id"]),
                        "name": str(t["name"]),
                        "connections": projected_conns,
                    }
                )
            return result

    async def get_observer_connection_events(
        self,
        *,
        since: datetime | None = None,
        team_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        async with self._lock:
            cutoff = _ensure_utc(since) if since is not None else None
            events = []
            for ev in self._connection_events:
                ts = _ensure_utc(ev["timestamp"])
                if cutoff is not None and ts < cutoff:
                    continue
                if team_id and team_id not in {ev["source_team_id"], ev["target_team_id"]}:
                    continue
                events.append(
                    {
                        "source_team_id": str(ev["source_team_id"]),
                        "target_team_id": str(ev["target_team_id"]),
                        "status": ev["status"],
                        "timestamp": ts,
                    }
                )
            events.sort(key=lambda e: e["timestamp"], reverse=True)
            return events[:limit]
