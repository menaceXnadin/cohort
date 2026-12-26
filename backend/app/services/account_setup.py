"""First passwords: a new account gets one nobody knows, and a link with which its owner chooses their own.

The link is returned once, for the office to hand over; while email is on it is also sent by email.
"""
from __future__ import annotations

import secrets
from datetime import datetime
from typing import NamedTuple, Optional, Sequence

from sqlalchemy import update

from app.core.security import aget_password_hash
from app.models import PasswordResetToken, User
from app.services import auth_sessions, email_outbox


class SetupLink(NamedTuple):
    url: str
    expires_at: datetime


async def first_password_hash(password: Optional[str] = None) -> str:
    """The hash of ``password``, or of a random one that nobody knows."""
    return await aget_password_hash(password or secrets.token_urlsafe(32))


async def new_link(db, user: User) -> SetupLink:
    """A fresh link to choose a password, also sent by email; the ones given out before stop working.
    The caller commits."""
    await db.execute(update(PasswordResetToken).where(
        PasswordResetToken.user_id == user.id, PasswordResetToken.is_used.is_(False)).values(is_used=True))
    token, raw = auth_sessions.new_reset_token(user.id, "setup")
    db.add(token)
    await db.flush()
    await email_outbox.enqueue_setup_links(db, [user.id])
    return SetupLink(auth_sessions.reset_url(raw), token.expires_at)


async def new_links(db, user_ids: Sequence[int]) -> list[str]:
    """Links for accounts that were just made, in the same order. The caller commits."""
    made = [auth_sessions.new_reset_token(i, "setup") for i in user_ids]
    db.add_all(token for token, _ in made)
    await db.flush()
    await email_outbox.enqueue_setup_links(db, user_ids)
    return [auth_sessions.reset_url(raw) for _, raw in made]


def link_fields(link: Optional[SetupLink]) -> dict:
    """The two response fields; both ``None`` when no link was made."""
    return {"setup_url": link.url if link else None, "link_expires_at": link.expires_at if link else None}
