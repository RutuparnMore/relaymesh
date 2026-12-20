from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TicketType = Literal["bug", "feature", "help"]


class ProofAssetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    filename: str
    content_type: str
    size_bytes: int = Field(ge=0)
    url: str
    uploaded_by: str
    uploaded_at: datetime


class TicketCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: TicketType
    title: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=5, max_length=5000)
    target_team_id: str = Field(min_length=1, max_length=64)
    assigned_to: str | None = Field(default=None, max_length=64)


class TicketAssignRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assigned_to: str | None = Field(default=None, max_length=64)


class TicketResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: TicketType
    title: str
    description: str
    resolved: bool
    created_at: datetime
    created_by: str
    created_by_name: str = ""
    assigned_to: str | None = None
    assigned_to_name: str | None = None
    resolved_at: datetime | None = None
    resolved_by: str | None = None
    resolved_by_name: str | None = None
    proof: list[str] = Field(default_factory=list)
    proof_assets: list[ProofAssetResponse] = Field(default_factory=list)
    source_team_id: str
    source_team_name: str = ""
    target_team_id: str
    target_team_name: str = ""


class TicketListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TicketResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
