"""Exams: timetable, rooms, seats and who may sit (DOMAIN_RULES §10b)."""
from datetime import date, time
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    admin_permissions, get_current_student, get_teacher_for_user, has_role, require_admin_role, require_permission,
    require_teacher_or_admin,
)
from app.core import permissions
from app.core.database import get_db
from app.models import Student, User
from app.services import exams
from app.services.domain_errors import DomainError
from app.services.results import ClassKey, Viewer

router = APIRouter(prefix="/exams", tags=["exams"])

manage_exams = require_permission(permissions.MANAGE_EXAMS)


class RoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    capacity: int = Field(ge=1, le=2000)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def tidy(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Give the room a name")
        return value


class RoomBooking(BaseModel):
    room_id: int
    invigilator_id: Optional[int] = None


class ExamRequest(BaseModel):
    term_id: int
    faculty_id: int
    semester: int = Field(ge=1, le=8)
    subject_id: int
    exam_date: date
    start_time: time
    end_time: time
    rooms: List[RoomBooking] = Field(default_factory=list, max_length=50)

    @field_validator("start_time", "end_time")
    @classmethod
    def wall_clock(cls, value: time) -> time:
        return value.replace(second=0, microsecond=0, tzinfo=None)


class PublishRequest(BaseModel):
    term_id: int
    faculty_id: Optional[int] = None
    semester: Optional[int] = Field(None, ge=1, le=8)


class DecisionRequest(BaseModel):
    allowed: Optional[bool] = None
    reason: Optional[str] = Field(None, max_length=500)


async def _viewer(db: AsyncSession, user: User) -> Viewer:
    if has_role(user, "admin"):
        return Viewer(user.id, None, True, permissions.MANAGE_EXAMS in await admin_permissions(db, user))
    teacher = await get_teacher_for_user(db, user)
    return Viewer(user.id, teacher.id if teacher else None, False, False)


async def _commit(db: AsyncSession, change):
    """Run a change and commit it; a refused one leaves nothing behind."""
    try:
        result = await change
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


@router.get("/classes")
async def list_classes(
    term_id: Optional[int] = None,
    faculty_id: Optional[int] = None,
    semester: Optional[int] = Query(None, ge=1, le=8),
    status: Optional[Literal["not_scheduled", "draft", "published"]] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(require_admin_role),
    db: AsyncSession = Depends(get_db),
):
    """Classes of a term with their exam, the scheduled ones first."""
    return await exams.list_classes(db, term_id=term_id, faculty_id=faculty_id, semester=semester, status=status,
                                    skip=skip, limit=limit)


@router.get("/rooms")
async def list_rooms(exam_date: Optional[date] = None, start_time: Optional[time] = None, end_time: Optional[time] = None,
                     exam_id: Optional[int] = None, _: User = Depends(require_admin_role), db: AsyncSession = Depends(get_db)):
    """Rooms for exams. With a time, `free` leaves out the seats other exams use then."""
    return await exams.list_rooms(db, day=exam_date, start=start_time, end=end_time, exam_id=exam_id)


@router.post("/rooms")
async def add_room(data: RoomRequest, _: User = Depends(manage_exams), db: AsyncSession = Depends(get_db)):
    room = await _commit(db, exams.save_room(db, None, **data.model_dump()))
    return {"id": room.id}


@router.put("/rooms/{room_id}")
async def change_room(room_id: int, data: RoomRequest, _: User = Depends(manage_exams), db: AsyncSession = Depends(get_db)):
    await _commit(db, exams.save_room(db, room_id, **data.model_dump()))
    return {"id": room_id}


@router.delete("/rooms/{room_id}")
async def delete_room(room_id: int, _: User = Depends(manage_exams), db: AsyncSession = Depends(get_db)):
    await _commit(db, exams.delete_room(db, room_id))
    return {"message": "Room deleted"}


@router.get("/me")
async def my_exams(student: Student = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    """The student's published exams."""
    return await exams.exams_of_student(db, student)


@router.get("/teaching")
async def exams_of_teacher(user: User = Depends(require_teacher_or_admin), db: AsyncSession = Depends(get_db)):
    """Published exams of the teacher's classes and those they watch over."""
    teacher = await get_teacher_for_user(db, user)
    return await exams.exams_of_teacher(db, teacher.id) if teacher else []


@router.put("")
async def save_exam(data: ExamRequest, user: User = Depends(manage_exams), db: AsyncSession = Depends(get_db)):
    """Schedule or change the exam of a class, and seat its students in the rooms."""
    key = ClassKey(data.term_id, data.faculty_id, data.semester, data.subject_id)
    rooms = [exams.RoomChoice(r.room_id, r.invigilator_id) for r in data.rooms]
    exam = await _commit(db, exams.save(db, key, day=data.exam_date, start=data.start_time, end=data.end_time,
                                        rooms=rooms, actor=user))
    return {"id": exam.id}


@router.post("/publish")
async def publish(data: PublishRequest, user: User = Depends(manage_exams), db: AsyncSession = Depends(get_db)):
    """Show the draft exams of a term to students and teachers, and tell the students."""
    return {"published": await _commit(db, exams.publish(db, data.term_id, faculty_id=data.faculty_id,
                                                         semester=data.semester, actor=user))}


@router.get("/{exam_id}")
async def get_exam(exam_id: int, user: User = Depends(require_teacher_or_admin), db: AsyncSession = Depends(get_db)):
    """An exam with its rooms, students, seats and who may sit."""
    try:
        return await exams.exam_view(db, exam_id, await _viewer(db, user))
    except DomainError as err:
        raise err.to_http_exception()


@router.delete("/{exam_id}")
async def delete_exam(exam_id: int, user: User = Depends(manage_exams), db: AsyncSession = Depends(get_db)):
    await _commit(db, exams.remove(db, exam_id, user))
    return {"message": "Exam removed"}


@router.post("/{exam_id}/seats")
async def fill_seats(exam_id: int, _: User = Depends(manage_exams), db: AsyncSession = Depends(get_db)):
    """Seat students who joined the class since the rooms were chosen."""
    await _commit(db, exams.fill_seats(db, exam_id))
    return {"message": "Seats given"}


@router.put("/{exam_id}/students/{student_id}")
async def decide(exam_id: int, student_id: int, data: DecisionRequest, user: User = Depends(manage_exams),
                 db: AsyncSession = Depends(get_db)):
    """Let a student sit, or not, whatever their attendance; `allowed: null` goes back to the rule."""
    await _commit(db, exams.decide(db, exam_id, student_id, allowed=data.allowed, reason=(data.reason or "").strip(), actor=user))
    return {"message": "Saved"}
