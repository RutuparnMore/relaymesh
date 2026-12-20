"""Strictly sanitized schemas for the Observation Plane.

Every model forbids extra fields so ticket text, message bodies, user PII,
or proof asset URLs can never leak across the plane boundary.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

ConnectionStatus = Literal["active", "idle"]
TimeWindow = Literal["1h", "24h", "7d", "all"]


class ObserverStep1Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class ObserverAdminSignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    designation: str = Field(default="Platform Administrator", min_length=2, max_length=100)
    invite_code: str = Field(min_length=1, max_length=256)
    new_team_name: str | None = Field(default=None, max_length=80)
    new_team_description: str = Field(default="", max_length=500)


class ObserverStep1Response(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["mfa_setup_required", "mfa_required"]
    challenge_token: str
    expires_in: int
    # Populated only during first-time MFA enrollment
    totp_secret: str | None = None
    otpauth_uri: str | None = None
    qr_data_uri: str | None = None


class ObserverMfaVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    challenge_token: str = Field(min_length=10, max_length=2048)
    code: str = Field(min_length=6, max_length=8)


class ObserverProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    scope: Literal["connections_metadata"] = "connections_metadata"
    mfa_verified: bool = True
    session_expires_at: datetime | None = None
    last_viewed_at: datetime | None = None


class ObserverSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_in: int
    observer: ObserverProfile


class ConnectionEventPayload(BaseModel):
    """Canonical payload emitted by ConnectionEventEmitter and broadcast on /ws/observer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source_team_id: str
    target_team_id: str
    status: ConnectionStatus
    timestamp: datetime


class ObserverTeamNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str


class ObserverConnectionEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_team_id: str
    target_team_id: str
    status: ConnectionStatus
    active_count: int = Field(ge=0)
    event_count: int = Field(ge=0)
    last_activity_at: datetime | None = None


class TopologyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nodes: list[ObserverTeamNode]
    edges: list[ObserverConnectionEdge]
    window: TimeWindow
    filtered_team_id: str | None = None
    generated_at: datetime


class ObserverEventsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    events: list[ConnectionEventPayload]
    window: TimeWindow
    filtered_team_id: str | None = None


class ObserverAuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: str
    actor_hint: str
    ip_address: str
    user_agent: str
    success: bool
    detail: str
    timestamp: datetime


class ObserverAuditResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[ObserverAuditEntry]
