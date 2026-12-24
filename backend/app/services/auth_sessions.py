"""Sign-in sessions and the login throttle (docs/system/architecture.md, "Sign-in and sessions").

Access tokens stay short-lived JWTs, but each carries the id of a ``user_sessions`` row (``sid``),
so logout and password changes take effect at once instead of when the token expires.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utc_now
from app.core.config import settings
from app.core.security import create_access_token
from app.models import LoginFailure, PasswordResetToken, User, UserSession

THROTTLE_WINDOW = timedelta(minutes=15)
# The per-account-and-address limit stops guessing without letting a stranger elsewhere lock the
# owner out. The other two catch distributed guessing and one address trying many accounts; they
# are high because a whole campus can share one public address.
MAX_FAILURES_EMAIL_AND_IP = 10
MAX_FAILURES_EMAIL = 50
MAX_FAILURES_IP = 300


def hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


RESET_LINK_LIFETIME = timedelta(hours=1)
SETUP_LINK_LIFETIME = timedelta(days=14)  # handed out on paper or by email, so it needs time


def reset_url(raw: str) -> str:
    return f"{settings.frontend_base_url}/reset-password?token={raw}"


def new_reset_token(user_id: int, purpose: str = "reset") -> tuple[PasswordResetToken, str]:
    """The row to store (hash only) and the raw token, which exists nowhere else."""
    raw, now = secrets.token_urlsafe(32), utc_now()
    row = PasswordResetToken(user_id=user_id, token=hash_reset_token(raw),
                             expires_at=now + (SETUP_LINK_LIFETIME if purpose == "setup" else RESET_LINK_LIFETIME),
                             created_at=now, purpose=purpose)
    return row, raw


def access_token_for(user: User, session_id: str) -> str:
    return create_access_token({"sub": str(user.id), "role": user.role.value, "sid": session_id})


async def start_session(db: AsyncSession, user: User) -> str:
    """Create a session row (not committed) and return its id."""
    now = utc_now()
    session = UserSession(id=uuid4().hex, user_id=user.id, created_at=now,
                          expires_at=now + timedelta(days=settings.session_max_days))
    db.add(session)
    await db.flush()
    return session.id


async def revoke_session(db: AsyncSession, session_id: str) -> None:
    await db.execute(update(UserSession)
                     .where(UserSession.id == session_id, UserSession.revoked_at.is_(None))
                     .values(revoked_at=utc_now()))


async def revoke_user_sessions(db: AsyncSession, user_id: int, *, keep: Optional[str] = None) -> None:
    """Sign the user out everywhere, except on session ``keep``."""
    stmt = update(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    if keep:
        stmt = stmt.where(UserSession.id != keep)
    await db.execute(stmt.values(revoked_at=utc_now()))


async def login_retry_after(db: AsyncSession, email: str, ip: str) -> Optional[int]:
    """Seconds to wait before another attempt is allowed, or ``None`` when it is allowed now."""
    now = utc_now()
    since = now - THROTTLE_WINDOW
    by_email, by_ip = LoginFailure.email == email, LoginFailure.ip_address == ip
    waits = []
    for conditions, limit in (((by_email, by_ip), MAX_FAILURES_EMAIL_AND_IP),
                              ((by_email,), MAX_FAILURES_EMAIL), ((by_ip,), MAX_FAILURES_IP)):
        # The limit-th newest failure: once it leaves the window, fewer than ``limit`` remain.
        blocking: Optional[datetime] = (await db.execute(
            select(LoginFailure.created_at).where(*conditions, LoginFailure.created_at > since)
            .order_by(LoginFailure.created_at.desc()).offset(limit - 1).limit(1)
        )).scalar()
        if blocking is not None:
            waits.append((blocking + THROTTLE_WINDOW - now).total_seconds())
    return max(1, int(max(waits)) + 1) if waits else None


async def record_login_failure(db: AsyncSession, email: str, ip: str) -> None:
    db.add(LoginFailure(email=email, ip_address=ip, created_at=utc_now()))
    await db.commit()


async def clear_login_failures(db: AsyncSession, email: str, ip: str) -> None:
    """After a successful sign-in (not committed)."""
    await db.execute(delete(LoginFailure).where(LoginFailure.email == email, LoginFailure.ip_address == ip))


async def purge_expired(db: AsyncSession) -> None:
    """Drop rows that can no longer affect anything (called by the scheduler)."""
    now = utc_now()
    await db.execute(delete(LoginFailure).where(LoginFailure.created_at < now - THROTTLE_WINDOW))
    await db.execute(delete(UserSession).where(func.coalesce(UserSession.revoked_at, UserSession.expires_at) < now - timedelta(days=1)))
    await db.commit()
