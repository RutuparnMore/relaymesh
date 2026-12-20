from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ConnectionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    team_id: str
    status: Literal["active", "idle"]
    active_ticket_count: int = Field(ge=0)
    total_ticket_count: int = Field(ge=0)
    last_activity_at: datetime


class TeamCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=500)


class TeamUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=80)
    description: str | None = Field(default=None, max_length=500)


class TeamResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    description: str
    member_count: int = Field(ge=0)
    connections: list[ConnectionSummary] = Field(default_factory=list)
