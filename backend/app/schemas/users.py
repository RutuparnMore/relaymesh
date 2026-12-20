from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

UserRole = Literal["member", "lead", "admin"]


class UserCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)
    designation: str = Field(min_length=2, max_length=100)
    role: UserRole = "member"
    team_id: str = Field(min_length=1, max_length=64)


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=2, max_length=100)
    designation: str | None = Field(default=None, min_length=2, max_length=100)
    role: UserRole | None = None
    team_id: str | None = Field(default=None, min_length=1, max_length=64)


class UserResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    email: EmailStr
    designation: str
    role: UserRole
    team_id: str
    team_name: str = ""
