"""The university's own name, address and logo (DOMAIN_RULES §19), printed on documents and ID cards.

The words are the setting ``university``; the logo has its own table so that settings stay small.
Everything here is public. Functions flush; the caller commits.
"""
from __future__ import annotations

import asyncio
import io
from typing import Annotated, Any, Optional

from PIL import Image
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select

from app.core.clock import app_now
from app.models import SystemSetting, UniversityLogo, User
from app.services.domain_errors import DomainError, invalid, not_found

SETTING_KEY = "university"
MAX_LOGO_BYTES = 2 * 1024 * 1024
MAX_LOGO_PIXELS = 25_000_000
LOGO_SIDE = 512


def _line(longest: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, max_length=longest)]


class University(BaseModel):
    """An empty text means it isn't printed."""
    model_config = ConfigDict(extra="forbid")
    name: _line(120) = ""
    address: _line(200) = ""
    phone: _line(50) = ""
    email: _line(120) = ""
    website: _line(120) = ""
    card_signer: _line(60) = ""  # who signs ID cards, e.g. "Registrar"


async def get(db) -> dict[str, Any]:
    stored = (await db.execute(select(SystemSetting.value).where(SystemSetting.key == SETTING_KEY))).scalar() or {}
    return {**{f: str(stored.get(f) or "") for f in University.model_fields}, "logo_at": stored.get("logo_at")}


async def _change(db, actor: User, changes: dict[str, Any]) -> None:
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == SETTING_KEY).with_for_update())).scalars().first()
    if row is None:
        row = SystemSetting(key=SETTING_KEY, category="general", data_type="json", is_active=True, value={},
                            description="Name, address and logo of the university, for documents and ID cards")
        db.add(row)
    row.value, row.updated_by = {**(row.value or {}), **changes}, actor.id
    await db.flush()


async def save(db, university: University, actor: User) -> None:
    await _change(db, actor, university.model_dump())


def _as_png(data: bytes) -> bytes:
    """Written anew, so nothing but the picture itself is kept."""
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as picture:
            if picture.width * picture.height > MAX_LOGO_PIXELS:
                raise invalid("logo_too_large", "This picture has too many pixels. Use a smaller one.")
            picture = picture.convert("RGBA")
    except DomainError:
        raise
    except Exception:  # Pillow raises many kinds for broken files
        raise invalid("logo_unreadable", "This picture can't be read. Use a PNG or JPG file.") from None
    picture.thumbnail((LOGO_SIDE, LOGO_SIDE))
    out = io.BytesIO()
    picture.save(out, "PNG", optimize=True)
    return out.getvalue()


async def set_logo(db, data: bytes, actor: User) -> None:
    image = await asyncio.to_thread(_as_png, data)
    await _change(db, actor, {"logo_at": app_now().isoformat()})  # also makes parallel uploads wait
    row = await db.get(UniversityLogo, 1)
    if row is None:
        db.add(UniversityLogo(id=1, image=image))
    else:
        row.image = image
    await db.flush()


async def remove_logo(db, actor: User) -> None:
    await _change(db, actor, {"logo_at": None})
    if row := await db.get(UniversityLogo, 1):
        await db.delete(row)
    await db.flush()


async def logo(db) -> bytes:
    image: Optional[bytes] = (await db.execute(select(UniversityLogo.image))).scalar()
    if image is None:
        raise not_found("logo")
    return image
