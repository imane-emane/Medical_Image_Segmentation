"""Session management routes (list, view, revoke)."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DBSession

from app.api.deps import Principal, get_db, require_registered
from app.db.models import UserSession
from app.schemas.session import RevokeResponse, SessionOut

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.get("", response_model=list[SessionOut], summary="List my login sessions")
def list_sessions(principal: Principal = Depends(require_registered), db: DBSession = Depends(get_db)):
    return db.scalars(
        select(UserSession)
        .where(UserSession.user_id == principal.user.id)
        .order_by(UserSession.created_at.desc(), UserSession.id.desc())
    ).all()


@router.get("/{session_id}", response_model=SessionOut, summary="Get one of my sessions")
def get_session(session_id: int, principal: Principal = Depends(require_registered), db: DBSession = Depends(get_db)):
    session = db.scalar(
        select(UserSession).where(UserSession.id == session_id, UserSession.user_id == principal.user.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    return session


@router.delete("", response_model=RevokeResponse, summary="Revoke all my sessions except the current one")
def revoke_other_sessions(principal: Principal = Depends(require_registered), db: DBSession = Depends(get_db)):
    result = db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == principal.user.id,
            UserSession.id != principal.session.id,
            UserSession.is_active.is_(True),
        )
        .values(is_active=False)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return RevokeResponse(revoked=int(result.rowcount or 0))


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Revoke one of my sessions (logout)")
def revoke_session(
    session_id: int, principal: Principal = Depends(require_registered), db: DBSession = Depends(get_db)
) -> Response:
    session = db.scalar(
        select(UserSession).where(UserSession.id == session_id, UserSession.user_id == principal.user.id)
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    session.is_active = False
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)