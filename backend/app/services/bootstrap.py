"""Create the optional bootstrap admin account on first startup."""

import logging

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.base import SessionLocal
from app.db.models import ROLE_ADMIN, User

logger = logging.getLogger(__name__)


def ensure_bootstrap_admin() -> None:
    """If ADMIN_USERNAME/ADMIN_EMAIL/ADMIN_PASSWORD are set, create that admin if missing."""
    settings = get_settings()
    username = (settings.admin_username or "").strip()
    email = (settings.admin_email or "").strip().lower()
    password = settings.admin_password or ""
    if not (username and email and password):
        return

    with SessionLocal() as db:
        existing = db.scalar(select(User).where(func.lower(User.username) == username.lower()))
        if existing is not None:
            return
        admin = User(
            username=username,
            email=email,
            full_name="Administrator",
            hashed_password=hash_password(password),
            role=ROLE_ADMIN,
            is_active=True,
        )
        db.add(admin)
        db.commit()
        logger.info("Bootstrap admin account '%s' created", username)