"""Hostels: rooms, places of students and monthly fees (DOMAIN_RULES §17).

Everything an admin sees or does here needs ``manage_hostel``; a student sees their own place.
"""
from datetime import date
from decimal import Decimal
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_student, require_permission
from app.core import permissions
from app.core.database import get_db
from app.models import Student, User
from app.services import hostel
from app.services.domain_errors import DomainError
from app.services.hostel import HostelValues, RoomValues

router = APIRouter(prefix="/hostels", tags=["hostels"])

manage_hostel = require_permission(permissions.MANAGE_HOSTEL)


def _words(longest: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=longest)]


def _maybe(longest: int):
    return Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=longest)]]


class HostelBody(BaseModel):
    name: _words(100)
    residents: Literal["women", "men", "everyone"] = "everyone"
    address: _maybe(300) = None
    warden_name: _maybe(255) = None
    warden_phone: _maybe(20) = None

    def values(self) -> HostelValues:
        return HostelValues(self.name, self.residents, self.address or None, self.warden_name or None, self.warden_phone or None)


class RoomBody(BaseModel):
    floor: _maybe(20) = None
    beds: int = Field(ge=1, le=50)
    monthly_fee: Optional[Decimal] = Field(None, gt=0, le=10_000_000, decimal_places=2)

    def values(self) -> RoomValues:
        return RoomValues(self.floor or None, self.beds, self.monthly_fee)


class NewRoomsBody(RoomBody):
    numbers: List[_words(20)] = Field(min_length=1, max_length=100)


class ChangeRoomBody(RoomBody):
    number: _words(20)
    in_use: bool = True


class PlaceBody(BaseModel):
    student_id: int
    room_id: int
    moved_in: date


class MoveBody(BaseModel):
    room_id: int
    on: date


class EndBody(BaseModel):
    on: date


class BillBody(BaseModel):
    hostel_id: int
    month: date
    due_on: date


class ReasonBody(BaseModel):
    reason: _words(300)


async def _commit(db: AsyncSession, change):
    """Run a change and commit it; a refused one leaves nothing behind."""
    try:
        result = await change
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


async def _read(result):
    try:
        return await result
    except DomainError as err:
        raise err.to_http_exception()


def _search(text: Optional[str]) -> Optional[str]:
    return (text or "").strip() or None


@router.get("")
async def list_hostels(_: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    return {"hostels": await hostel.list_hostels(db)}


@router.post("")
async def add_hostel(body: HostelBody, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    return {"id": (await _commit(db, hostel.save_hostel(db, None, body.values()))).id}


@router.get("/me")
async def my_place(student: Student = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    return await hostel.my_place(db, student)


@router.get("/students")
async def find_students(search: str = Query(min_length=1, max_length=100), _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    """Up to 10 students by name or ID, with the place they have."""
    return {"students": await hostel.find_students(db, search.strip())}


@router.get("/stays")
async def list_stays(status: Literal["current", "past"] = "current", hostel_id: Optional[int] = None,
                     search: Optional[str] = Query(None, max_length=100), skip: int = Query(0, ge=0),
                     limit: int = Query(50, ge=1, le=200), _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    return await hostel.list_stays(db, status=status, hostel_id=hostel_id, search=_search(search), skip=skip, limit=limit)


@router.post("/stays")
async def give_place(body: PlaceBody, admin: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    return {"id": (await _commit(db, hostel.give_place(db, body.student_id, body.room_id, body.moved_in, admin))).id}


@router.post("/stays/{stay_id}/move")
async def move(stay_id: int, body: MoveBody, admin: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    await _commit(db, hostel.move(db, stay_id, body.room_id, body.on, admin))
    return {"message": "Moved"}


@router.post("/stays/{stay_id}/end")
async def end_stay(stay_id: int, body: EndBody, admin: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    """The student moves out; a place that hasn't begun is cancelled."""
    await _commit(db, hostel.end(db, stay_id, body.on, admin))
    return {"message": "Ended"}


@router.get("/bills")
async def list_bills(hostel_id: Optional[int] = None, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                     _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    return await hostel.list_bills(db, hostel_id=hostel_id, skip=skip, limit=limit)


@router.get("/bills/preview")
async def preview_bill(hostel_id: int, month: date, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    """How many students charging the month would reach, and the sum."""
    return await _read(hostel.preview_bill(db, hostel_id, month))


@router.post("/bills")
async def charge_month(body: BillBody, admin: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    return {"charged": await _commit(db, hostel.charge_month(db, body.hostel_id, body.month, body.due_on, admin))}


@router.post("/bills/{bill_id}/undo")
async def undo_bill(bill_id: int, body: ReasonBody, admin: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    return {"cancelled": await _commit(db, hostel.undo_bill(db, bill_id, body.reason, admin))}


@router.put("/rooms/{room_id}")
async def change_room(room_id: int, body: ChangeRoomBody, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    await _commit(db, hostel.change_room(db, room_id, body.number, body.in_use, body.values()))
    return {"id": room_id}


@router.delete("/rooms/{room_id}")
async def delete_room(room_id: int, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    await _commit(db, hostel.delete_room(db, room_id))
    return {"message": "Room deleted"}


@router.get("/{hostel_id}")
async def get_hostel(hostel_id: int, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    """One hostel with its rooms and who lives in them."""
    return await _read(hostel.get_hostel(db, hostel_id))


@router.put("/{hostel_id}")
async def change_hostel(hostel_id: int, body: HostelBody, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    await _commit(db, hostel.save_hostel(db, hostel_id, body.values()))
    return {"id": hostel_id}


@router.delete("/{hostel_id}")
async def delete_hostel(hostel_id: int, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    await _commit(db, hostel.delete_hostel(db, hostel_id))
    return {"message": "Hostel deleted"}


@router.post("/{hostel_id}/rooms")
async def add_rooms(hostel_id: int, body: NewRoomsBody, _: User = Depends(manage_hostel), db: AsyncSession = Depends(get_db)):
    """One or many alike rooms."""
    return {"added": await _commit(db, hostel.add_rooms(db, hostel_id, body.numbers, body.values()))}
