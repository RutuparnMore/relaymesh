"""Database repository protocol enforcing dual-plane projection boundaries."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any


class DuplicateEntityError(Exception):
    """Raised when a unique constraint (team name, user email, observer name) is violated."""


class EntityNotFoundError(Exception):
    """Raised when a referenced document does not exist."""


class DataStore(ABC):
    mode: str
    supports_transactions: bool

    @abstractmethod
    async def connect(self) -> None: ...

    @abstractmethod
    async def close(self) -> None: ...

    # ---- Teams ----
    @abstractmethod
    async def list_teams(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def get_team(self, team_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def get_team_by_name(self, name: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def create_team(self, *, name: str, description: str) -> dict[str, Any]: ...

    @abstractmethod
    async def update_team(
        self, team_id: str, *, name: str | None = None, description: str | None = None
    ) -> dict[str, Any] | None: ...

    # ---- Users ----
    @abstractmethod
    async def list_users(self, *, team_id: str | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def get_user(self, user_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def get_user_by_email(self, email: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def create_user_and_increment_team(
        self,
        *,
        name: str,
        email: str,
        password_hash: str,
        designation: str,
        role: str,
        team_id: str,
    ) -> dict[str, Any]: ...

    @abstractmethod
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
        """Atomically creates a new team and its founding user."""

    @abstractmethod
    async def update_user_and_rebalance_teams(
        self,
        user_id: str,
        *,
        name: str | None = None,
        designation: str | None = None,
        role: str | None = None,
        team_id: str | None = None,
    ) -> dict[str, Any] | None: ...

    @abstractmethod
    async def delete_user_and_decrement_team(self, user_id: str) -> bool: ...

    @abstractmethod
    async def stage_user_totp_secret(
        self, user_id: str, *, totp_secret_enc: str
    ) -> dict[str, Any] | None: ...

    @abstractmethod
    async def activate_user_totp(
        self, user_id: str, *, last_totp_step: int
    ) -> dict[str, Any] | None: ...

    @abstractmethod
    async def record_user_totp_step(
        self, user_id: str, *, last_totp_step: int
    ) -> None: ...

    @abstractmethod
    async def bump_user_token_version(self, user_id: str) -> None: ...

    @abstractmethod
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
    ) -> None: ...

    @abstractmethod
    async def list_workspace_audit_events(self, *, limit: int = 100) -> list[dict[str, Any]]: ...

    # ---- Tickets ----
    @abstractmethod
    async def get_ticket(self, ticket_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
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
    ) -> tuple[list[dict[str, Any]], int]: ...

    @abstractmethod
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
    ) -> dict[str, Any]: ...

    @abstractmethod
    async def add_proof_to_ticket(
        self,
        ticket_id: str,
        *,
        proof_key: str,
        asset_meta: dict[str, Any],
    ) -> dict[str, Any] | None: ...

    @abstractmethod
    async def assign_ticket(
        self, ticket_id: str, *, assigned_to: str | None
    ) -> dict[str, Any] | None: ...

    @abstractmethod
    async def resolve_ticket_and_update_connection(
        self,
        ticket_id: str,
        *,
        resolved_by: str,
        resolved_at: datetime,
    ) -> tuple[dict[str, Any], str]:
        """Atomically resolves ticket and updates both teams' connections[] ledger.

        Returns (updated_ticket, new_edge_status).
        """

    @abstractmethod
    async def reopen_ticket_and_activate_connection(
        self,
        ticket_id: str,
        *,
        reopened_at: datetime,
    ) -> tuple[dict[str, Any], str]: ...

    @abstractmethod
    async def touch_connection_activity(
        self,
        *,
        source_team_id: str,
        target_team_id: str,
        timestamp: datetime,
    ) -> str: ...

    # ---- Messages ----
    @abstractmethod
    async def list_messages(self, ticket_id: str, *, limit: int = 200) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def create_message(
        self,
        *,
        ticket_id: str,
        sender_id: str,
        sender_team_id: str,
        content: str,
        sent_at: datetime,
    ) -> dict[str, Any]: ...

    # ---- Observers (isolated admin-bound entity) ----
    @abstractmethod
    async def get_observer_by_id(self, observer_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def get_observer_by_name(self, name: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def get_observer_by_admin_user_id(self, admin_user_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    async def upsert_observer_for_admin(
        self, *, admin_user_id: str, name: str
    ) -> dict[str, Any]: ...

    @abstractmethod
    async def stage_observer_totp_secret(
        self, observer_id: str, *, totp_secret_enc: str
    ) -> dict[str, Any] | None: ...

    @abstractmethod
    async def activate_observer_totp(
        self, observer_id: str, *, last_totp_step: int
    ) -> dict[str, Any] | None: ...

    @abstractmethod
    async def record_observer_totp_step(
        self, observer_id: str, *, last_totp_step: int
    ) -> None: ...

    @abstractmethod
    async def bump_observer_token_version(self, observer_id: str) -> None: ...

    @abstractmethod
    async def revoke_observer_sessions_for_admin(self, admin_user_id: str) -> None: ...

    @abstractmethod
    async def update_observer_last_viewed(
        self, observer_id: str, *, viewed_at: datetime
    ) -> None: ...

    @abstractmethod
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
    ) -> None: ...

    @abstractmethod
    async def list_observer_audit_events(self, *, limit: int = 100) -> list[dict[str, Any]]: ...

    # ---- Strictly scrubbed Observation Plane projections ----
    @abstractmethod
    async def get_observer_team_projections(self) -> list[dict[str, Any]]:
        """Returns ONLY {id, name, connections} from teams at the DB projection stage."""

    @abstractmethod
    async def get_observer_connection_events(
        self,
        *,
        since: datetime | None = None,
        team_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Returns ONLY {source_team_id, target_team_id, status, timestamp}."""
