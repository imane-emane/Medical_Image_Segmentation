"""User-related request and response schemas."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]+$"
RESERVED_USERNAMES = {"guest"}


def _check_password_strength(password: str) -> str:
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ValueError("Password must contain at least one letter and one number")
    return password


def _clean_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class UserCreate(BaseModel):
    """Body for POST /auth/register."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=50, pattern=USERNAME_PATTERN)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=120)

    @field_validator("username")
    @classmethod
    def _username(cls, value: str) -> str:
        value = value.strip()
        if value.lower() in RESERVED_USERNAMES:
            raise ValueError("This username is reserved")
        return value

    @field_validator("password")
    @classmethod
    def _password(cls, value: str) -> str:
        return _check_password_strength(value)

    @field_validator("full_name")
    @classmethod
    def _full_name(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class UserLogin(BaseModel):
    """Body for POST /auth/login. `username` may also be an email address."""

    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username")
    @classmethod
    def _username(cls, value: str) -> str:
        return value.strip()


class UserUpdate(BaseModel):
    """Body for PATCH /auth/me. Only the provided fields are changed."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr | None = None
    full_name: str | None = Field(default=None, max_length=120)
    current_password: str | None = Field(default=None, max_length=128)
    new_password: str | None = Field(default=None, min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _new_password(cls, value: str | None) -> str | None:
        if value is not None:
            _check_password_strength(value)
        return value

    @field_validator("full_name")
    @classmethod
    def _full_name(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def _password_change_needs_current(self) -> "UserUpdate":
        if self.new_password is not None and not self.current_password:
            raise ValueError("current_password is required to set a new_password")
        if self.current_password is not None and self.new_password is None:
            raise ValueError("new_password is required when current_password is provided")
        return self


class AdminUserUpdate(BaseModel):
    """Body for PATCH /users/{id} (admin only)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr | None = None
    full_name: str | None = Field(default=None, max_length=120)
    role: Literal["user", "admin"] | None = None
    is_active: bool | None = None

    @field_validator("full_name")
    @classmethod
    def _full_name(cls, value: str | None) -> str | None:
        return _clean_optional_text(value)


class UserOut(BaseModel):
    """Public representation of a user (never includes the password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    full_name: str | None
    role: str
    is_active: bool
    created_at: datetime


class UserList(BaseModel):
    total: int
    items: list[UserOut]