"""Authentication routes: register, login, logout, profile (me)."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.api.deps import AUTH_HEADERS, Principal, get_db, require_registered
from app.core.config import get_settings
from app.core.security import (
    hash_password,
    session_expiry,
    utcnow,
    verify_password,
    generate_session_token,
)
from app.db.models import ROLE_GUEST, ROLE_USER, User, UserSession
from app.schemas.session import TokenResponse
from app.schemas.user import UserCreate, UserLogin, UserOut, UserUpdate
from app.services import predictions as prediction_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_meta(request: Request) -> tuple[str | None, str | None]:
    """Return (user-agent, ip) truncated to fit the database columns."""
    user_agent = request.headers.get("user-agent")
    ip_address = request.client.host if request.client else None
    return (user_agent[:255] if user_agent else None, ip_address)


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
def register(payload: UserCreate, db: DBSession = Depends(get_db)):
    username_lower = payload.username.lower()
    email_lower = str(payload.email).lower()

    existing = db.scalar(
        select(User).where(
            or_(func.lower(User.username) == username_lower, func.lower(User.email) == email_lower)
        )
    )
    if existing is not None:
        field_name = "Username" if existing.username.lower() == username_lower else "Email"
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"{field_name} is already registered")

    user = User(
        username=payload.username,
        email=email_lower,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role=ROLE_USER,
        is_active=True,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username or email is already registered")
    db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse, summary="Log in and receive a session token")
def login(payload: UserLogin, request: Request, db: DBSession = Depends(get_db)):
    identifier = payload.username.lower()
    user = db.scalar(
        select(User).where(or_(func.lower(User.username) == identifier, func.lower(User.email) == identifier))
    )

    # The guest account is anonymous-only and can never be logged into.
    if user is None or user.role == ROLE_GUEST or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers=AUTH_HEADERS,
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is disabled")

    settings = get_settings()
    user_agent, ip_address = _client_meta(request)
    session = UserSession(
        user_id=user.id,
        token=generate_session_token(),
        user_agent=user_agent,
        ip_address=ip_address,
        is_active=True,
        expires_at=session_expiry(settings.session_ttl_hours),
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    return TokenResponse(
        access_token=session.token,
        expires_at=session.expires_at,
        user=UserOut.model_validate(user),
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke the current session token")
def logout(principal: Principal = Depends(require_registered), db: DBSession = Depends(get_db)) -> Response:
    principal.session.is_active = False
    principal.session.last_used_at = utcnow()
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut, summary="Get the current account")
def read_me(principal: Principal = Depends(require_registered)):
    return principal.user


@router.patch("/me", response_model=UserOut, summary="Update profile, email or password")
def update_me(
    payload: UserUpdate,
    principal: Principal = Depends(require_registered),
    db: DBSession = Depends(get_db),
):
    user = principal.user
    provided = payload.model_fields_set

    if payload.email is not None and str(payload.email).lower() != user.email.lower():
        email_lower = str(payload.email).lower()
        conflict = db.scalar(select(User).where(func.lower(User.email) == email_lower, User.id != user.id))
        if conflict is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")
        user.email = email_lower

    if "full_name" in provided:
        user.full_name = payload.full_name

    if payload.new_password is not None:
        if not verify_password(payload.current_password or "", user.hashed_password):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="current_password is incorrect")
        user.hashed_password = hash_password(payload.new_password)
        # Log out every other session after a password change.
        db.execute(
            update(UserSession)
            .where(
                UserSession.user_id == user.id,
                UserSession.id != principal.session.id,
                UserSession.is_active.is_(True),
            )
            .values(is_active=False)
            .execution_options(synchronize_session=False)
        )

    user.updated_at = utcnow()
    db.commit()
    db.refresh(user)
    return user


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, summary="Delete my account and all my data")
def delete_me(principal: Principal = Depends(require_registered), db: DBSession = Depends(get_db)) -> Response:
    user = principal.user
    uploads, masks = prediction_service.collect_user_files(db, user.id)

    db.delete(user)  # cascades to sessions, images, predictions and metrics
    db.commit()
    prediction_service.remove_files(uploads, masks)
    return Response(status_code=status.HTTP_204_NO_CONTENT)