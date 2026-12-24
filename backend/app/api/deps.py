"""Shared FastAPI dependencies: database session, current principal, ownership checks."""

from dataclasses import dataclass
from typing import Iterator

from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.security import GUEST_SESSION_TOKEN, ensure_utc, utcnow
from app.db.base import get_db_session
from app.db.models import ROLE_ADMIN, ROLE_GUEST, Image, Metric, Prediction, User, UserSession

bearer_scheme = HTTPBearer(
    auto_error=False,
    description="Token from POST /auth/login. Optional: requests without a token use the guest session.",
)

AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}


def get_db() -> Iterator[DBSession]:
    """FastAPI dependency that provides a database session per request."""
    yield from get_db_session()


@dataclass
class Principal:
    """Who is making the request: a registered user or the anonymous guest."""

    user: User
    session: UserSession

    @property
    def is_guest(self) -> bool:
        return self.user.role == ROLE_GUEST

    @property
    def is_admin(self) -> bool:
        return self.user.role == ROLE_ADMIN


def _principal_from_token(db: DBSession, token: str) -> Principal:
    session = db.scalar(
        select(UserSession).options(selectinload(UserSession.user)).where(UserSession.token == token)
    )
    if session is None or not session.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session token",
            headers=AUTH_HEADERS,
        )

    if session.expires_at is not None and ensure_utc(session.expires_at) <= utcnow():
        session.is_active = False
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has expired. Please log in again.",
            headers=AUTH_HEADERS,
        )

    user = session.user
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is disabled.")

    session.last_used_at = utcnow()
    db.commit()
    return Principal(user=user, session=session)


def _get_or_create_guest_principal(db: DBSession, request: Request) -> Principal:
    """Anonymous frontend visitors share one guest user + guest session."""
    settings = get_settings()

    guest = db.scalar(select(User).where(User.username == settings.guest_username))
    if guest is None:
        guest = User(
            username=settings.guest_username,
            email="guest@guest.local",
            full_name="Guest",
            hashed_password="!",  # never matches verify_password(): guest cannot log in
            role=ROLE_GUEST,
            is_active=True,
        )
        db.add(guest)
        try:
            db.commit()
        except IntegrityError:  # created concurrently by another request
            db.rollback()
            guest = db.scalar(select(User).where(User.username == settings.guest_username))
        db.refresh(guest)

    if not guest.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Guest account is disabled.")

    session = db.scalar(select(UserSession).where(UserSession.token == GUEST_SESSION_TOKEN))
    if session is None:
        session = UserSession(
            user_id=guest.id,
            token=GUEST_SESSION_TOKEN,
            user_agent="anonymous-guest",
            ip_address=request.client.host if request.client else None,
            is_active=True,
            expires_at=None,  # guest session never expires
        )
        db.add(session)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            session = db.scalar(select(UserSession).where(UserSession.token == GUEST_SESSION_TOKEN))
        db.refresh(session)
    elif not session.is_active:
        session.is_active = True
        db.commit()

    return Principal(user=guest, session=session)


def get_principal(
    request: Request,
    db: DBSession = Depends(get_db),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_session_token: str | None = Header(default=None, alias="X-Session-Token"),
) -> Principal:
    """Resolve the caller from a bearer token, or fall back to the guest session."""
    token = credentials.credentials if credentials else (x_session_token or "").strip() or None
    if token:
        return _principal_from_token(db, token)
    return _get_or_create_guest_principal(db, request)


def require_registered(principal: Principal = Depends(get_principal)) -> Principal:
    """Dependency for endpoints that need a real, logged-in account."""
    if principal.is_guest:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Register or log in first.",
            headers=AUTH_HEADERS,
        )
    return principal


def require_admin(principal: Principal = Depends(get_principal)) -> Principal:
    """Dependency for admin-only endpoints."""
    if not principal.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin privileges required.")
    return principal


# ---------------------------------------------------------------------------
# Ownership helpers: users can only touch their own records (admins can see all)
# ---------------------------------------------------------------------------

def get_owned_image(db: DBSession, principal: Principal, image_id: int) -> Image:
    image = db.get(Image, image_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    if image.user_id != principal.user.id and not principal.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this image")
    return image


def get_owned_prediction(db: DBSession, principal: Principal, prediction_id: int) -> Prediction:
    prediction = db.get(Prediction, prediction_id)
    if prediction is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prediction not found")
    if prediction.user_id != principal.user.id and not principal.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this prediction"
        )
    return prediction


def get_owned_metric(db: DBSession, principal: Principal, metric_id: int) -> Metric:
    metric = db.get(Metric, metric_id)
    if metric is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Metric not found")
    owner_id = metric.prediction.user_id if metric.prediction is not None else None
    if owner_id != principal.user.id and not principal.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this metric")
    return metric