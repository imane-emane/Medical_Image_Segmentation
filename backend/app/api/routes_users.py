"""Admin user-management routes (list, get, update, delete)."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DBSession

from app.api.deps import Principal, get_db, require_admin
from app.core.security import utcnow
from app.db.models import ROLE_ADMIN, ROLE_GUEST, User
from app.schemas.user import AdminUserUpdate, UserList, UserOut
from app.services import predictions as prediction_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=UserList, summary="List users (admin only)")
def list_users(
    search: str | None = Query(default=None, max_length=100, description="Filter by username or email"),
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    _: Principal = Depends(require_admin),
    db: DBSession = Depends(get_db),
):
    conditions = []
    if search:
        pattern = f"%{search}%"
        conditions.append(or_(User.username.ilike(pattern), User.email.ilike(pattern)))

    total = db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    users = db.scalars(
        select(User).where(*conditions).order_by(User.created_at.desc(), User.id.desc()).offset(skip).limit(limit)
    ).all()
    return UserList(total=total, items=users)


@router.get("/{user_id}", response_model=UserOut, summary="Get a user (admin only)")
def get_user(user_id: int, principal: Principal = Depends(require_admin), db: DBSession = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


@router.patch("/{user_id}", response_model=UserOut, summary="Update a user's role, status or profile (admin only)")
def update_user(
    user_id: int,
    payload: AdminUserUpdate,
    principal: Principal = Depends(require_admin),
    db: DBSession = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.role == ROLE_GUEST:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The guest account cannot be modified")

    provided = payload.model_fields_set

    if payload.email is not None and str(payload.email).lower() != user.email.lower():
        email_lower = str(payload.email).lower()
        conflict = db.scalar(select(User).where(func.lower(User.email) == email_lower, User.id != user.id))
        if conflict is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")
        user.email = email_lower

    if "full_name" in provided:
        user.full_name = payload.full_name

    if payload.role is not None and payload.role != user.role:
        if user.id == principal.user.id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot change your own role")
        user.role = payload.role

    if payload.is_active is not None and payload.is_active != user.is_active:
        if user.id == principal.user.id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot deactivate your own account")
        user.is_active = payload.is_active

    user.updated_at = utcnow()
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")
    db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a user and all their data (admin only)")
def delete_user(user_id: int, principal: Principal = Depends(require_admin), db: DBSession = Depends(get_db)) -> Response:
    if user_id == principal.user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You cannot delete your own account here")

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if user.role == ROLE_GUEST:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="The guest account cannot be deleted")

    uploads, masks = prediction_service.collect_user_files(db, user.id)
    db.delete(user)
    db.commit()
    prediction_service.remove_files(uploads, masks)
    return Response(status_code=status.HTTP_204_NO_CONTENT)