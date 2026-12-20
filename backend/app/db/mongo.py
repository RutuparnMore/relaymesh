"""MongoDB AsyncIO (Motor) DataStore with indexes, ACID transactions, and DB projection scrubbing."""

from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from bson import ObjectId
from bson.errors import InvalidId
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING
from pymongo.errors import DuplicateKeyError

from app.db.base import DataStore, DuplicateEntityError, EntityNotFoundError

logger = logging.getLogger(__name__)


def _to_oid(value: str | None) -> ObjectId | None:
    if value is None:
        return None
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        return None


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _norm_team(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {
        "id": str(doc["_id"]),
        "name": doc["name"],
        "description": doc.get("description", ""),
        "member_count": int(doc.get("member_count", 0)),
        "connections": [
            {
                "team_id": str(c["team_id"]),
                "status": c["status"],
                "active_ticket_count": int(c.get("active_ticket_count", 0)),
                "total_ticket_count": int(c.get("total_ticket_count", 0)),
                "last_activity_at": _ensure_utc(c["last_activity_at"]),
            }
            for c in doc.get("connections", [])
        ],
    }


def _norm_user(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {
        "id": str(doc["_id"]),
        "name": doc["name"],
        "email": doc["email"],
        "password_hash": doc["password_hash"],
        "designation": doc.get("designation", ""),
        "role": doc["role"],
        "team_id": str(doc["team_id"]),
        "totp_secret_enc": doc.get("totp_secret_enc"),
        "totp_enabled": bool(doc.get("totp_enabled", False)),
        "last_totp_step": int(doc["last_totp_step"]) if doc.get("last_totp_step") is not None else None,
        "token_version": int(doc.get("token_version", 1)),
    }


def _norm_ticket(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {
        "id": str(doc["_id"]),
        "type": doc["type"],
        "title": doc["title"],
        "description": doc["description"],
        "resolved": bool(doc.get("resolved", False)),
        "created_at": _ensure_utc(doc["created_at"]),
        "created_by": str(doc["created_by"]),
        "assigned_to": str(doc["assigned_to"]) if doc.get("assigned_to") else None,
        "resolved_at": _ensure_utc(doc.get("resolved_at")),
        "resolved_by": str(doc["resolved_by"]) if doc.get("resolved_by") else None,
        "proof": list(doc.get("proof", [])),
        "proof_assets_meta": [
            {
                "key": str(m["key"]),
                "filename": str(m["filename"]),
                "content_type": str(m["content_type"]),
                "size_bytes": int(m["size_bytes"]),
                "uploaded_by": str(m["uploaded_by"]),
                "uploaded_at": _ensure_utc(m["uploaded_at"]),
            }
            for m in doc.get("proof_assets_meta", [])
        ],
        "source_team_id": str(doc["source_team_id"]),
        "target_team_id": str(doc["target_team_id"]),
    }


def _norm_message(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {
        "id": str(doc["_id"]),
        "ticket_id": str(doc["ticket_id"]),
        "sender_id": str(doc["sender_id"]),
        "sender_team_id": str(doc["sender_team_id"]),
        "content": doc["content"],
        "sent_at": _ensure_utc(doc["sent_at"]),
    }


def _norm_observer(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {
        "id": str(doc["_id"]),
        "admin_user_id": str(doc["admin_user_id"]) if doc.get("admin_user_id") else "",
        "name": doc["name"],
        "scope": doc.get("scope", "connections_metadata"),
        "totp_secret_enc": doc.get("totp_secret_enc"),
        "totp_enabled": bool(doc.get("totp_enabled", False)),
        "last_totp_step": int(doc["last_totp_step"]) if doc.get("last_totp_step") is not None else None,
        "token_version": int(doc.get("token_version", 1)),
        "is_active": bool(doc.get("is_active", True)),
        "last_viewed_at": _ensure_utc(doc.get("last_viewed_at")),
    }


class MongoDataStore(DataStore):
    mode = "mongodb"

    def __init__(self, uri: str, db_name: str, connect_timeout_ms: int = 2500) -> None:
        self._uri = uri
        self._db_name = db_name
        self._connect_timeout_ms = connect_timeout_ms
        self._client: AsyncIOMotorClient | None = None
        self._db: AsyncIOMotorDatabase | None = None
        self.supports_transactions = False

    @property
    def db(self) -> AsyncIOMotorDatabase:
        if self._db is None:
            raise RuntimeError("MongoDataStore is not connected.")
        return self._db

    async def connect(self) -> None:
        self._client = AsyncIOMotorClient(
            self._uri,
            serverSelectionTimeoutMS=self._connect_timeout_ms,
            tz_aware=True,
        )
        hello = await self._client.admin.command("hello")
        self.supports_transactions = bool(hello.get("setName") or hello.get("msg") == "isdbgrid")
        self._db = self._client[self._db_name]
        await self._ensure_indexes()
        logger.info(
            "Connected to MongoDB db=%s (transactions=%s).",
            self._db_name,
            self.supports_transactions,
        )

    async def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
            self._db = None

    async def _ensure_indexes(self) -> None:
        await self.db.teams.create_index([("name", ASCENDING)], unique=True, name="uniq_team_name")
        await self.db.users.create_index([("email", ASCENDING)], unique=True, name="uniq_user_email")
        await self.db.users.create_index(
            [("team_id", ASCENDING), ("role", ASCENDING)], name="idx_user_team_role"
        )
        # Required compound indexes from spec + participant team_ids multikey index
        await self.db.tickets.create_index(
            [("team_ids", ASCENDING), ("resolved", ASCENDING)], name="idx_ticket_team_resolved"
        )
        await self.db.tickets.create_index(
            [("source_team_id", ASCENDING), ("target_team_id", ASCENDING)],
            name="idx_ticket_src_tgt",
        )
        await self.db.tickets.create_index(
            [("source_team_id", ASCENDING), ("resolved", ASCENDING)], name="idx_ticket_src_resolved"
        )
        await self.db.tickets.create_index(
            [("target_team_id", ASCENDING), ("resolved", ASCENDING)], name="idx_ticket_tgt_resolved"
        )
        await self.db.tickets.create_index([("created_at", DESCENDING)], name="idx_ticket_created_at")
        await self.db.messages.create_index(
            [("ticket_id", ASCENDING), ("sent_at", ASCENDING)], name="idx_msg_ticket_sent"
        )
        await self.db.observers.create_index(
            [("name", ASCENDING)], unique=True, name="uniq_observer_name"
        )
        await self.db.observers.create_index(
            [("admin_user_id", ASCENDING)],
            unique=True,
            sparse=True,
            name="uniq_observer_admin_user",
        )
        await self.db.observer_audit_log.create_index(
            [("timestamp", DESCENDING)], name="idx_obs_audit_ts"
        )
        await self.db.workspace_audit_log.create_index(
            [("timestamp", DESCENDING)], name="idx_ws_audit_ts"
        )
        await self.db.connection_events.create_index(
            [("timestamp", DESCENDING)], name="idx_conn_ev_ts"
        )
        await self.db.connection_events.create_index(
            [("source_team_id", ASCENDING), ("target_team_id", ASCENDING), ("timestamp", DESCENDING)],
            name="idx_conn_ev_pair_ts",
        )

    @asynccontextmanager
    async def _transaction_session(self):
        if self._client is None or not self.supports_transactions:
            yield None
            return
        async with await self._client.start_session() as session:
            async with session.start_transaction():
                yield session

    async def _pair_open_count(
        self, team_a: ObjectId, team_b: ObjectId, session=None
    ) -> int:
        return await self.db.tickets.count_documents(
            {
                "resolved": False,
                "$or": [
                    {"source_team_id": team_a, "target_team_id": team_b},
                    {"source_team_id": team_b, "target_team_id": team_a},
                ],
            },
            session=session,
        )

    async def _upsert_connection_edge(
        self,
        *,
        owner_team_id: ObjectId,
        peer_team_id: ObjectId,
        active_count: int,
        increment_total: int,
        timestamp: datetime,
        session=None,
    ) -> str:
        status = "active" if active_count > 0 else "idle"
        res = await self.db.teams.update_one(
            {"_id": owner_team_id, "connections.team_id": peer_team_id},
            {
                "$set": {
                    "connections.$.status": status,
                    "connections.$.active_ticket_count": active_count,
                    "connections.$.last_activity_at": timestamp,
                },
                "$inc": {"connections.$.total_ticket_count": increment_total},
            },
            session=session,
        )
        if res.matched_count == 0:
            await self.db.teams.update_one(
                {"_id": owner_team_id},
                {
                    "$push": {
                        "connections": {
                            "team_id": peer_team_id,
                            "status": status,
                            "active_ticket_count": active_count,
                            "total_ticket_count": max(0, increment_total),
                            "last_activity_at": timestamp,
                        }
                    }
                },
                session=session,
            )
        return status

    # ---- Teams ----
    async def list_teams(self) -> list[dict[str, Any]]:
        cursor = self.db.teams.find({}).sort("name", ASCENDING)
        docs = await cursor.to_list(length=500)
        return [_norm_team(d) for d in docs if d is not None]

    async def get_team(self, team_id: str) -> dict[str, Any] | None:
        oid = _to_oid(team_id)
        if oid is None:
            return None
        return _norm_team(await self.db.teams.find_one({"_id": oid}))

    async def get_team_by_name(self, name: str) -> dict[str, Any] | None:
        regex = f"^{re.escape(name.strip())}$"
        doc = await self.db.teams.find_one({"name": {"$regex": regex, "$options": "i"}})
        return _norm_team(doc)

    async def create_team(self, *, name: str, description: str) -> dict[str, Any]:
        doc = {
            "name": name.strip(),
            "description": description.strip(),
            "member_count": 0,
            "connections": [],
        }
        try:
            res = await self.db.teams.insert_one(doc)
        except DuplicateKeyError as exc:
            raise DuplicateEntityError(f"Team '{name}' already exists.") from exc
        doc["_id"] = res.inserted_id
        return _norm_team(doc)  # type: ignore[return-value]

    async def update_team(
        self, team_id: str, *, name: str | None = None, description: str | None = None
    ) -> dict[str, Any] | None:
        oid = _to_oid(team_id)
        if oid is None:
            return None
        updates: dict[str, Any] = {}
        if name is not None:
            updates["name"] = name.strip()
        if description is not None:
            updates["description"] = description.strip()
        if not updates:
            return await self.get_team(team_id)
        try:
            await self.db.teams.update_one({"_id": oid}, {"$set": updates})
        except DuplicateKeyError as exc:
            raise DuplicateEntityError(f"Team '{name}' already exists.") from exc
        return await self.get_team(team_id)

    # ---- Users ----
    async def list_users(self, *, team_id: str | None = None) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if team_id:
            oid = _to_oid(team_id)
            if oid is None:
                return []
            query["team_id"] = oid
        docs = await self.db.users.find(query).sort("name", ASCENDING).to_list(length=1000)
        return [_norm_user(d) for d in docs if d is not None]

    async def get_user(self, user_id: str) -> dict[str, Any] | None:
        oid = _to_oid(user_id)
        if oid is None:
            return None
        return _norm_user(await self.db.users.find_one({"_id": oid}))

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        doc = await self.db.users.find_one({"email": email.strip().lower()})
        return _norm_user(doc)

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
        team_oid = _to_oid(team_id)
        if team_oid is None:
            raise EntityNotFoundError("Team not found.")
        try:
            async with self._transaction_session() as session:
                team = await self.db.teams.find_one({"_id": team_oid}, {"_id": 1}, session=session)
                if team is None:
                    raise EntityNotFoundError("Team not found.")
                doc = {
                    "name": name.strip(),
                    "email": email.strip().lower(),
                    "password_hash": password_hash,
                    "designation": designation.strip(),
                    "role": role,
                    "team_id": team_oid,
                    "totp_secret_enc": None,
                    "totp_enabled": False,
                    "last_totp_step": None,
                    "token_version": 1,
                }
                res = await self.db.users.insert_one(doc, session=session)
                await self.db.teams.update_one(
                    {"_id": team_oid}, {"$inc": {"member_count": 1}}, session=session
                )
                doc["_id"] = res.inserted_id
                return _norm_user(doc)  # type: ignore[return-value]
        except DuplicateKeyError as exc:
            raise DuplicateEntityError(f"User email '{email}' already exists.") from exc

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
        norm_email = email.strip().lower()
        try:
            async with self._transaction_session() as session:
                if not self.supports_transactions:
                    # Guard against orphan team creation on standalone MongoDB in dev mode
                    existing_user = await self.db.users.find_one(
                        {"email": norm_email}, {"_id": 1}, session=session
                    )
                    if existing_user is not None:
                        raise DuplicateEntityError(f"User email '{email}' already exists.")
                team_doc = {
                    "name": team_name.strip(),
                    "description": team_description.strip(),
                    "member_count": 1,
                    "connections": [],
                }
                team_res = await self.db.teams.insert_one(team_doc, session=session)
                team_doc["_id"] = team_res.inserted_id
                user_doc = {
                    "name": name.strip(),
                    "email": norm_email,
                    "password_hash": password_hash,
                    "designation": designation.strip(),
                    "role": role,
                    "team_id": team_res.inserted_id,
                    "totp_secret_enc": None,
                    "totp_enabled": False,
                    "last_totp_step": None,
                    "token_version": 1,
                }
                try:
                    user_res = await self.db.users.insert_one(user_doc, session=session)
                except DuplicateKeyError:
                    if not self.supports_transactions:
                        await self.db.teams.delete_one({"_id": team_res.inserted_id})
                    raise
                user_doc["_id"] = user_res.inserted_id
                return _norm_team(team_doc), _norm_user(user_doc)  # type: ignore[return-value]
        except DuplicateKeyError as exc:
            raise DuplicateEntityError(
                f"Team '{team_name}' or email '{email}' already exists."
            ) from exc

    async def stage_user_totp_secret(
        self, user_id: str, *, totp_secret_enc: str
    ) -> dict[str, Any] | None:
        oid = _to_oid(user_id)
        if oid is None:
            return None
        doc = await self.db.users.find_one_and_update(
            {"_id": oid},
            {
                "$set": {
                    "totp_secret_enc": totp_secret_enc,
                    "totp_enabled": False,
                    "last_totp_step": None,
                }
            },
            return_document=True,
        )
        return _norm_user(doc)

    async def activate_user_totp(
        self, user_id: str, *, last_totp_step: int
    ) -> dict[str, Any] | None:
        oid = _to_oid(user_id)
        if oid is None:
            return None
        doc = await self.db.users.find_one_and_update(
            {"_id": oid},
            {
                "$set": {"totp_enabled": True, "last_totp_step": int(last_totp_step)},
                "$inc": {"token_version": 1},
            },
            return_document=True,
        )
        return _norm_user(doc)

    async def record_user_totp_step(
        self, user_id: str, *, last_totp_step: int
    ) -> None:
        oid = _to_oid(user_id)
        if oid is None:
            return
        await self.db.users.update_one(
            {"_id": oid}, {"$set": {"last_totp_step": int(last_totp_step)}}
        )

    async def bump_user_token_version(self, user_id: str) -> None:
        oid = _to_oid(user_id)
        if oid is None:
            return
        await self.db.users.update_one(
            {"_id": oid}, {"$inc": {"token_version": 1}}
        )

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
        await self.db.workspace_audit_log.insert_one(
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

    async def list_workspace_audit_events(self, *, limit: int = 100) -> list[dict[str, Any]]:
        docs = (
            await self.db.workspace_audit_log.find({}, {"_id": 0})
            .sort("timestamp", DESCENDING)
            .limit(limit)
            .to_list(length=limit)
        )
        return [
            {
                "event": str(d["event"]),
                "actor_hint": str(d.get("actor_hint", "")),
                "ip_address": str(d.get("ip_address", "")),
                "user_agent": str(d.get("user_agent", "")),
                "success": bool(d.get("success", False)),
                "detail": str(d.get("detail", "")),
                "timestamp": _ensure_utc(d["timestamp"]),
            }
            for d in docs
        ]

    async def update_user_and_rebalance_teams(
        self,
        user_id: str,
        *,
        name: str | None = None,
        designation: str | None = None,
        role: str | None = None,
        team_id: str | None = None,
    ) -> dict[str, Any] | None:
        user_oid = _to_oid(user_id)
        if user_oid is None:
            return None
        async with self._transaction_session() as session:
            existing = await self.db.users.find_one({"_id": user_oid}, session=session)
            if existing is None:
                return None
            updates: dict[str, Any] = {}
            if name is not None:
                updates["name"] = name.strip()
            if designation is not None:
                updates["designation"] = designation.strip()
            if role is not None:
                updates["role"] = role
            if team_id is not None:
                new_team_oid = _to_oid(team_id)
                if new_team_oid is None:
                    raise EntityNotFoundError("Target team not found.")
                if new_team_oid != existing["team_id"]:
                    new_team = await self.db.teams.find_one(
                        {"_id": new_team_oid}, {"_id": 1}, session=session
                    )
                    if new_team is None:
                        raise EntityNotFoundError("Target team not found.")
                    await self.db.teams.update_one(
                        {"_id": existing["team_id"], "member_count": {"$gt": 0}},
                        {"$inc": {"member_count": -1}},
                        session=session,
                    )
                    await self.db.teams.update_one(
                        {"_id": new_team_oid},
                        {"$inc": {"member_count": 1}},
                        session=session,
                    )
                    updates["team_id"] = new_team_oid
            if updates:
                await self.db.users.update_one({"_id": user_oid}, {"$set": updates}, session=session)
            updated = await self.db.users.find_one({"_id": user_oid}, session=session)
            return _norm_user(updated)

    async def delete_user_and_decrement_team(self, user_id: str) -> bool:
        user_oid = _to_oid(user_id)
        if user_oid is None:
            return False
        async with self._transaction_session() as session:
            existing = await self.db.users.find_one_and_delete({"_id": user_oid}, session=session)
            if existing is None:
                return False
            await self.db.teams.update_one(
                {"_id": existing["team_id"], "member_count": {"$gt": 0}},
                {"$inc": {"member_count": -1}},
                session=session,
            )
            return True

    # ---- Tickets ----
    async def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        oid = _to_oid(ticket_id)
        if oid is None:
            return None
        return _norm_ticket(await self.db.tickets.find_one({"_id": oid}))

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
        query: dict[str, Any] = {}
        if source_team_id:
            oid = _to_oid(source_team_id)
            if oid is None:
                return [], 0
            query["source_team_id"] = oid
        if target_team_id:
            oid = _to_oid(target_team_id)
            if oid is None:
                return [], 0
            query["target_team_id"] = oid
        if team_id:
            oid = _to_oid(team_id)
            if oid is None:
                return [], 0
            query["team_ids"] = oid
        if ticket_type:
            query["type"] = ticket_type
        if resolved is not None:
            query["resolved"] = resolved
        if q:
            escaped = re.escape(q.strip())
            query["$or"] = [
                {"title": {"$regex": escaped, "$options": "i"}},
                {"description": {"$regex": escaped, "$options": "i"}},
            ]
        total = await self.db.tickets.count_documents(query)
        docs = (
            await self.db.tickets.find(query)
            .sort("created_at", DESCENDING)
            .skip(offset)
            .limit(limit)
            .to_list(length=limit)
        )
        return [_norm_ticket(d) for d in docs if d is not None], total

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
        src_oid = _to_oid(source_team_id)
        tgt_oid = _to_oid(target_team_id)
        creator_oid = _to_oid(created_by)
        assignee_oid = _to_oid(assigned_to) if assigned_to else None
        if src_oid is None or tgt_oid is None or creator_oid is None:
            raise EntityNotFoundError("Invalid team or user identifier.")
        ts = _ensure_utc(created_at)
        assert ts is not None

        async with self._transaction_session() as session:
            src_exists = await self.db.teams.find_one({"_id": src_oid}, {"_id": 1}, session=session)
            tgt_exists = await self.db.teams.find_one({"_id": tgt_oid}, {"_id": 1}, session=session)
            if src_exists is None or tgt_exists is None:
                raise EntityNotFoundError("Source or target team not found.")
            doc = {
                "type": ticket_type,
                "title": title.strip(),
                "description": description.strip(),
                "resolved": False,
                "created_at": ts,
                "created_by": creator_oid,
                "assigned_to": assignee_oid,
                "resolved_at": None,
                "resolved_by": None,
                "proof": [],
                "proof_assets_meta": [],
                "source_team_id": src_oid,
                "target_team_id": tgt_oid,
                "team_ids": [src_oid, tgt_oid],
            }
            res = await self.db.tickets.insert_one(doc, session=session)
            doc["_id"] = res.inserted_id

            open_count = await self._pair_open_count(src_oid, tgt_oid, session=session)
            await self._upsert_connection_edge(
                owner_team_id=src_oid,
                peer_team_id=tgt_oid,
                active_count=open_count,
                increment_total=1,
                timestamp=ts,
                session=session,
            )
            await self._upsert_connection_edge(
                owner_team_id=tgt_oid,
                peer_team_id=src_oid,
                active_count=open_count,
                increment_total=1,
                timestamp=ts,
                session=session,
            )
            await self.db.connection_events.insert_one(
                {
                    "source_team_id": src_oid,
                    "target_team_id": tgt_oid,
                    "status": "active",
                    "timestamp": ts,
                },
                session=session,
            )
            return _norm_ticket(doc)  # type: ignore[return-value]

    async def add_proof_to_ticket(
        self,
        ticket_id: str,
        *,
        proof_key: str,
        asset_meta: dict[str, Any],
    ) -> dict[str, Any] | None:
        oid = _to_oid(ticket_id)
        if oid is None:
            return None
        res = await self.db.tickets.find_one_and_update(
            {"_id": oid},
            {"$push": {"proof": proof_key, "proof_assets_meta": asset_meta}},
            return_document=True,
        )
        return _norm_ticket(res)

    async def assign_ticket(
        self, ticket_id: str, *, assigned_to: str | None
    ) -> dict[str, Any] | None:
        oid = _to_oid(ticket_id)
        if oid is None:
            return None
        assignee_oid = _to_oid(assigned_to) if assigned_to else None
        res = await self.db.tickets.find_one_and_update(
            {"_id": oid},
            {"$set": {"assigned_to": assignee_oid}},
            return_document=True,
        )
        return _norm_ticket(res)

    async def resolve_ticket_and_update_connection(
        self,
        ticket_id: str,
        *,
        resolved_by: str,
        resolved_at: datetime,
    ) -> tuple[dict[str, Any], str]:
        oid = _to_oid(ticket_id)
        resolver_oid = _to_oid(resolved_by)
        if oid is None or resolver_oid is None:
            raise EntityNotFoundError("Ticket or user not found.")
        ts = _ensure_utc(resolved_at)
        assert ts is not None

        async with self._transaction_session() as session:
            updated = await self.db.tickets.find_one_and_update(
                {"_id": oid},
                {"$set": {"resolved": True, "resolved_by": resolver_oid, "resolved_at": ts}},
                return_document=True,
                session=session,
            )
            if updated is None:
                raise EntityNotFoundError("Ticket not found.")
            src_oid = updated["source_team_id"]
            tgt_oid = updated["target_team_id"]
            open_count = await self._pair_open_count(src_oid, tgt_oid, session=session)
            status = await self._upsert_connection_edge(
                owner_team_id=src_oid,
                peer_team_id=tgt_oid,
                active_count=open_count,
                increment_total=0,
                timestamp=ts,
                session=session,
            )
            await self._upsert_connection_edge(
                owner_team_id=tgt_oid,
                peer_team_id=src_oid,
                active_count=open_count,
                increment_total=0,
                timestamp=ts,
                session=session,
            )
            await self.db.connection_events.insert_one(
                {
                    "source_team_id": src_oid,
                    "target_team_id": tgt_oid,
                    "status": status,
                    "timestamp": ts,
                },
                session=session,
            )
            return _norm_ticket(updated), status  # type: ignore[return-value]

    async def reopen_ticket_and_activate_connection(
        self,
        ticket_id: str,
        *,
        reopened_at: datetime,
    ) -> tuple[dict[str, Any], str]:
        oid = _to_oid(ticket_id)
        if oid is None:
            raise EntityNotFoundError("Ticket not found.")
        ts = _ensure_utc(reopened_at)
        assert ts is not None

        async with self._transaction_session() as session:
            updated = await self.db.tickets.find_one_and_update(
                {"_id": oid},
                {"$set": {"resolved": False, "resolved_by": None, "resolved_at": None}},
                return_document=True,
                session=session,
            )
            if updated is None:
                raise EntityNotFoundError("Ticket not found.")
            src_oid = updated["source_team_id"]
            tgt_oid = updated["target_team_id"]
            open_count = await self._pair_open_count(src_oid, tgt_oid, session=session)
            status = await self._upsert_connection_edge(
                owner_team_id=src_oid,
                peer_team_id=tgt_oid,
                active_count=open_count,
                increment_total=0,
                timestamp=ts,
                session=session,
            )
            await self._upsert_connection_edge(
                owner_team_id=tgt_oid,
                peer_team_id=src_oid,
                active_count=open_count,
                increment_total=0,
                timestamp=ts,
                session=session,
            )
            await self.db.connection_events.insert_one(
                {
                    "source_team_id": src_oid,
                    "target_team_id": tgt_oid,
                    "status": status,
                    "timestamp": ts,
                },
                session=session,
            )
            return _norm_ticket(updated), status  # type: ignore[return-value]

    async def touch_connection_activity(
        self,
        *,
        source_team_id: str,
        target_team_id: str,
        timestamp: datetime,
    ) -> str:
        src_oid = _to_oid(source_team_id)
        tgt_oid = _to_oid(target_team_id)
        if src_oid is None or tgt_oid is None:
            return "idle"
        ts = _ensure_utc(timestamp)
        assert ts is not None
        open_count = await self._pair_open_count(src_oid, tgt_oid)
        status = "active" if open_count > 0 else "idle"
        await self._upsert_connection_edge(
            owner_team_id=src_oid,
            peer_team_id=tgt_oid,
            active_count=open_count,
            increment_total=0,
            timestamp=ts,
        )
        await self._upsert_connection_edge(
            owner_team_id=tgt_oid,
            peer_team_id=src_oid,
            active_count=open_count,
            increment_total=0,
            timestamp=ts,
        )
        await self.db.connection_events.insert_one(
            {
                "source_team_id": src_oid,
                "target_team_id": tgt_oid,
                "status": status,
                "timestamp": ts,
            }
        )
        return status

    # ---- Messages ----
    async def list_messages(self, ticket_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        oid = _to_oid(ticket_id)
        if oid is None:
            return []
        docs = (
            await self.db.messages.find({"ticket_id": oid})
            .sort("sent_at", ASCENDING)
            .limit(limit)
            .to_list(length=limit)
        )
        return [_norm_message(d) for d in docs if d is not None]

    async def create_message(
        self,
        *,
        ticket_id: str,
        sender_id: str,
        sender_team_id: str,
        content: str,
        sent_at: datetime,
    ) -> dict[str, Any]:
        t_oid = _to_oid(ticket_id)
        s_oid = _to_oid(sender_id)
        st_oid = _to_oid(sender_team_id)
        if t_oid is None or s_oid is None or st_oid is None:
            raise EntityNotFoundError("Invalid ticket or user identifier.")
        doc = {
            "ticket_id": t_oid,
            "sender_id": s_oid,
            "sender_team_id": st_oid,
            "content": content,
            "sent_at": _ensure_utc(sent_at),
        }
        res = await self.db.messages.insert_one(doc)
        doc["_id"] = res.inserted_id
        return _norm_message(doc)  # type: ignore[return-value]

    # ---- Observers (isolated admin-bound entity) ----
    async def get_observer_by_id(self, observer_id: str) -> dict[str, Any] | None:
        oid = _to_oid(observer_id)
        if oid is None:
            return None
        return _norm_observer(await self.db.observers.find_one({"_id": oid}))

    async def get_observer_by_name(self, name: str) -> dict[str, Any] | None:
        doc = await self.db.observers.find_one({"name": name.strip().lower()})
        return _norm_observer(doc)

    async def get_observer_by_admin_user_id(self, admin_user_id: str) -> dict[str, Any] | None:
        admin_oid = _to_oid(admin_user_id)
        if admin_oid is None:
            return None
        return _norm_observer(await self.db.observers.find_one({"admin_user_id": admin_oid}))

    async def upsert_observer_for_admin(
        self, *, admin_user_id: str, name: str
    ) -> dict[str, Any]:
        admin_oid = _to_oid(admin_user_id)
        if admin_oid is None:
            raise EntityNotFoundError("Invalid admin user identifier.")
        norm_name = name.strip().lower()
        doc = await self.db.observers.find_one_and_update(
            {"admin_user_id": admin_oid},
            {
                "$set": {"name": norm_name, "is_active": True},
                "$setOnInsert": {
                    "scope": "connections_metadata",
                    "totp_secret_enc": None,
                    "totp_enabled": False,
                    "last_totp_step": None,
                    "token_version": 1,
                    "last_viewed_at": None,
                },
            },
            upsert=True,
            return_document=True,
        )
        return _norm_observer(doc)  # type: ignore[return-value]

    async def stage_observer_totp_secret(
        self, observer_id: str, *, totp_secret_enc: str
    ) -> dict[str, Any] | None:
        oid = _to_oid(observer_id)
        if oid is None:
            return None
        doc = await self.db.observers.find_one_and_update(
            {"_id": oid},
            {
                "$set": {
                    "totp_secret_enc": totp_secret_enc,
                    "totp_enabled": False,
                    "last_totp_step": None,
                }
            },
            return_document=True,
        )
        return _norm_observer(doc)

    async def activate_observer_totp(
        self, observer_id: str, *, last_totp_step: int
    ) -> dict[str, Any] | None:
        oid = _to_oid(observer_id)
        if oid is None:
            return None
        doc = await self.db.observers.find_one_and_update(
            {"_id": oid},
            {
                "$set": {"totp_enabled": True, "last_totp_step": int(last_totp_step)},
                "$inc": {"token_version": 1},
            },
            return_document=True,
        )
        return _norm_observer(doc)

    async def record_observer_totp_step(
        self, observer_id: str, *, last_totp_step: int
    ) -> None:
        oid = _to_oid(observer_id)
        if oid is None:
            return
        await self.db.observers.update_one(
            {"_id": oid}, {"$set": {"last_totp_step": int(last_totp_step)}}
        )

    async def bump_observer_token_version(self, observer_id: str) -> None:
        oid = _to_oid(observer_id)
        if oid is None:
            return
        await self.db.observers.update_one(
            {"_id": oid}, {"$inc": {"token_version": 1}}
        )

    async def revoke_observer_sessions_for_admin(self, admin_user_id: str) -> None:
        admin_oid = _to_oid(admin_user_id)
        if admin_oid is None:
            return
        await self.db.observers.update_one(
            {"admin_user_id": admin_oid},
            {"$set": {"is_active": False}, "$inc": {"token_version": 1}},
        )

    async def update_observer_last_viewed(
        self, observer_id: str, *, viewed_at: datetime
    ) -> None:
        oid = _to_oid(observer_id)
        if oid is None:
            return
        await self.db.observers.update_one(
            {"_id": oid}, {"$set": {"last_viewed_at": _ensure_utc(viewed_at)}}
        )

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
        await self.db.observer_audit_log.insert_one(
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

    async def list_observer_audit_events(self, *, limit: int = 100) -> list[dict[str, Any]]:
        docs = (
            await self.db.observer_audit_log.find({}, {"_id": 0})
            .sort("timestamp", DESCENDING)
            .limit(limit)
            .to_list(length=limit)
        )
        return [
            {
                "event": str(d["event"]),
                "actor_hint": str(d.get("actor_hint", "")),
                "ip_address": str(d.get("ip_address", "")),
                "user_agent": str(d.get("user_agent", "")),
                "success": bool(d.get("success", False)),
                "detail": str(d.get("detail", "")),
                "timestamp": _ensure_utc(d["timestamp"]),
            }
            for d in docs
        ]

    # ---- Strictly scrubbed Observation Plane projections ----
    async def get_observer_team_projections(self) -> list[dict[str, Any]]:
        # Only _id, name, and connections metadata leave MongoDB
        docs = (
            await self.db.teams.find(
                {},
                {
                    "_id": 1,
                    "name": 1,
                    "connections.team_id": 1,
                    "connections.status": 1,
                    "connections.active_ticket_count": 1,
                    "connections.total_ticket_count": 1,
                    "connections.last_activity_at": 1,
                },
            )
            .sort("name", ASCENDING)
            .to_list(length=500)
        )
        return [
            {
                "id": str(d["_id"]),
                "name": str(d["name"]),
                "connections": [
                    {
                        "team_id": str(c["team_id"]),
                        "status": c["status"],
                        "active_ticket_count": int(c.get("active_ticket_count", 0)),
                        "total_ticket_count": int(c.get("total_ticket_count", 0)),
                        "last_activity_at": _ensure_utc(c["last_activity_at"]),
                    }
                    for c in d.get("connections", [])
                ],
            }
            for d in docs
        ]

    async def get_observer_connection_events(
        self,
        *,
        since: datetime | None = None,
        team_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        query: dict[str, Any] = {}
        if since is not None:
            query["timestamp"] = {"$gte": _ensure_utc(since)}
        if team_id:
            oid = _to_oid(team_id)
            if oid is None:
                return []
            query["$or"] = [{"source_team_id": oid}, {"target_team_id": oid}]
        docs = (
            await self.db.connection_events.find(
                query,
                {
                    "_id": 0,
                    "source_team_id": 1,
                    "target_team_id": 1,
                    "status": 1,
                    "timestamp": 1,
                },
            )
            .sort("timestamp", DESCENDING)
            .limit(limit)
            .to_list(length=limit)
        )
        return [
            {
                "source_team_id": str(d["source_team_id"]),
                "target_team_id": str(d["target_team_id"]),
                "status": d["status"],
                "timestamp": _ensure_utc(d["timestamp"]),
            }
            for d in docs
        ]
