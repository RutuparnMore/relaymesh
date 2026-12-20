from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class PublicTeamOption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str


class UserLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class UserSignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    designation: str = Field(min_length=2, max_length=100)
    invite_code: str = Field(min_length=1, max_length=256)
    team_id: str | None = Field(default=None, min_length=1, max_length=64)
    new_team_name: str | None = Field(default=None, min_length=2, max_length=80)
    new_team_description: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _validate_team_choice(self) -> "UserSignupRequest":
        has_existing = bool(self.team_id)
        has_new = bool(self.new_team_name)
        if has_existing == has_new:
            raise ValueError(
                "Provide either team_id to join an existing team or new_team_name to create one."
            )
        return self


class UserStep1Response(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["mfa_setup_required", "mfa_required"]
    challenge_token: str
    expires_in: int
    totp_secret: str | None = None
    otpauth_uri: str | None = None
    qr_data_uri: str | None = None


class UserMfaVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    challenge_token: str = Field(min_length=10, max_length=2048)
    code: str = Field(min_length=6, max_length=8)


class AuthUserProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    email: EmailStr
    name: str
    designation: str
    role: Literal["member", "lead", "admin"]
    team_id: str
    team_name: str = ""
    mfa_verified: bool = True
    session_expires_at: datetime | None = None


class UserSessionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_in: int
    user: AuthUserProfile


class WorkspaceAuditEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event: str
    actor_hint: str
    ip_address: str
    user_agent: str
    success: bool
    detail: str
    timestamp: datetime


class WorkspaceAuditResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entries: list[WorkspaceAuditEntry]
