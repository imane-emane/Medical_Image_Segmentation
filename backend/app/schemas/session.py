"""Session / authentication response schemas."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.schemas.user import UserOut


class SessionOut(BaseModel):
    """A login session. The secret token is never returned in listings."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    user_agent: str | None
    ip_address: str | None
    is_active: bool
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None


class TokenResponse(BaseModel):
    """Returned by POST /auth/login."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime | None
    user: UserOut


class RevokeResponse(BaseModel):
    revoked: int