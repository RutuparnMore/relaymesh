from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MessageCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=4000)


class MessageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    ticket_id: str
    sender_id: str
    sender_name: str = ""
    sender_team_id: str
    sender_team_name: str = ""
    content: str
    sent_at: datetime
