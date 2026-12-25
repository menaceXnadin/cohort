"""Admissions (DOMAIN_RULES §15).

``/admissions/open``, ``/apply``, ``/status`` and ``/withdraw`` are for people without an account, so
they are limited per address. Everything else needs ``manage_admissions``, for reading too.
"""
import asyncio
import base64
from datetime import date
from typing import Annotated, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import AfterValidator, BaseModel, EmailStr, Field, StringConstraints, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.class_content import download_response
from app.api.dependencies import client_ip, require_face_engine, require_permission
from app.core import permissions
from app.core.database import get_db
from app.models import User
from app.services import admissions, class_content, email_outbox, student_photos
from app.services.admissions import FOLDER, Person, RoundValues
from app.services.domain_errors import DomainError, invalid

router = APIRouter(prefix="/admissions", tags=["admissions"])

manage_admissions = require_permission(permissions.MANAGE_ADMISSIONS)
MAX_PHOTO_SIZE = 5 * 1024 * 1024


def _words(longest: int):
    return Annotated[str, AfterValidator(lambda v: " ".join(v.split())), StringConstraints(strip_whitespace=True, min_length=1, max_length=longest)]


Email = Annotated[EmailStr, AfterValidator(str.lower)]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+() -]{5,20}$")]
Status = Literal["submitted", "waitlisted", "accepted", "rejected", "withdrawn", "enrolled"]


class PlaceBody(BaseModel):
    faculty_id: int
    seats: Optional[int] = Field(None, ge=1, le=100_000)


class RoundBody(BaseModel):
    name: _words(100)
    opens_on: date
    closes_on: date
    starts_on: date
    instructions: Annotated[Optional[str], StringConstraints(strip_whitespace=True, max_length=5000)] = None
    faculties: List[PlaceBody] = Field(min_length=1, max_length=200)

    def values(self) -> RoundValues:
        return RoundValues(self.name, self.opens_on, self.closes_on, self.starts_on, self.instructions or None,
                           {f.faculty_id: f.seats for f in self.faculties})


class ApplicationBody(BaseModel):
    round_id: int
    faculty_id: int
    full_name: _words(255)
    email: Email
    phone_number: Phone
    date_of_birth: date
    address: _words(300)
    guardian_name: _words(255)
    guardian_phone: Phone
    school: _words(255)
    qualification: _words(100)
    grade: _words(50)
    completed_year: int
    agreed: Literal[True]  # to the university using all this to handle the application


class OwnBody(BaseModel):
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
    email: Email


class DecisionBody(BaseModel):
    decision: Literal["accepted", "waitlisted", "rejected"]
    note: Annotated[Optional[str], StringConstraints(strip_whitespace=True, max_length=1000)] = None
    over_seats: bool = False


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


# ------------------------------------------------------------------------------- for applicants


@router.get("/open")
async def open_rounds(db: AsyncSession = Depends(get_db)):
    """Rounds people can apply in today, with their faculties."""
    return await admissions.open_rounds(db)


@router.post("/apply", dependencies=[Depends(require_face_engine)])
async def apply(request: Request, application: str = Form(max_length=20_000), photo: UploadFile = File(),
                files: List[UploadFile] = File([]), db: AsyncSession = Depends(get_db)):
    """``application`` is the form as JSON; ``photo`` must show one clear face; ``files`` are the
    certificates. Answers with the reference, which opens the status page, and whether it is emailed too."""
    stored: list = []
    try:
        ip = client_ip(request)
        await admissions.limit_requests(db, "apply", ip)
        await admissions.count_request(db, "apply", ip)
        try:
            body = ApplicationBody.model_validate_json(application)
        except ValidationError as err:
            raise HTTPException(status_code=422, detail=err.errors(include_url=False, include_context=False, include_input=False))
        person = Person(**body.model_dump(include=set(Person._fields)))
        await admissions.check_can_apply(db, body.round_id, body.faculty_id, person)
        if not files:
            raise invalid("files_required", "Add your certificate or mark sheet")
        if len(files) > admissions.MAX_FILES:
            raise invalid("too_many_files", f"At most {admissions.MAX_FILES} files")
        for f in files:
            admissions.check_file(f.filename, f.file, f.size or 0)
        if (photo.size or 0) > MAX_PHOTO_SIZE:
            raise DomainError("file_too_large", "The photo is larger than 5 MB", http_status=413)
        data = await asyncio.to_thread(photo.file.read)
        checked = await student_photos.check(db, base64.b64encode(data).decode("ascii"))
        for f in files:
            stored.append(await class_content.store_file(FOLDER, f.filename, f.file, f.size or 0))
        reference = await admissions.apply(db, body.round_id, body.faculty_id, person, photo=checked.image, files=stored)
        await db.commit()
        return {"reference": reference, "emailed": email_outbox.enabled()}
    except BaseException as err:
        await db.rollback()
        for f in stored:
            await class_content.delete_file(FOLDER, f["stored_name"])
        if isinstance(err, DomainError):
            raise err.to_http_exception()
        raise


async def _own(request: Request, db: AsyncSession, look_up):
    """Only failed look-ups count, so nobody can try out references."""
    ip = client_ip(request)
    try:
        await admissions.limit_requests(db, "status", ip)
        result = await look_up()
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        if err.code == "application_not_found":
            await admissions.count_request(db, "status", ip)
        raise err.to_http_exception()


@router.post("/status")
async def application_status(body: OwnBody, request: Request, db: AsyncSession = Depends(get_db)):
    """An applicant's own application, with its reference and email. POST keeps both out of addresses and logs."""
    return await _own(request, db, lambda: admissions.status_of(db, body.reference, body.email))


@router.post("/withdraw")
async def withdraw(body: OwnBody, request: Request, db: AsyncSession = Depends(get_db)):
    await _own(request, db, lambda: admissions.withdraw(db, body.reference, body.email))
    return {"message": "Withdrawn"}


# ------------------------------------------------------------------------------- for the office


@router.get("/rounds")
async def list_rounds(skip: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
                      _: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    return await admissions.list_rounds(db, skip=skip, limit=limit)


@router.post("/rounds")
async def add_round(body: RoundBody, admin: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    return {"id": (await _commit(db, admissions.save_round(db, None, body.values(), admin))).id}


@router.put("/rounds/{round_id}")
async def change_round(round_id: int, body: RoundBody, admin: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    await _commit(db, admissions.save_round(db, round_id, body.values(), admin))
    return {"id": round_id}


@router.delete("/rounds/{round_id}")
async def delete_round(round_id: int, _: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    await _commit(db, admissions.delete_round(db, round_id))
    return {"message": "Round deleted"}


@router.get("/applications")
async def list_applications(round_id: int, faculty_id: Optional[int] = None, status: Optional[Status] = None,
                            search: Optional[str] = Query(None, max_length=100), skip: int = Query(0, ge=0),
                            limit: int = Query(50, ge=1, le=200), _: User = Depends(manage_admissions),
                            db: AsyncSession = Depends(get_db)):
    return await admissions.list_applications(db, round_id, faculty_id=faculty_id, status=status,
                                              search=(search or "").strip() or None, skip=skip, limit=limit)


@router.get("/applications/{application_id}")
async def get_application(application_id: int, _: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    return await _read(admissions.application(db, application_id))


@router.get("/applications/{application_id}/photo")
async def get_photo(application_id: int, _: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    return Response(await _read(admissions.photo_of(db, application_id)), media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store"})


@router.get("/files/{file_id}")
async def get_file(file_id: int, _: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    path, name = await _read(admissions.file_of(db, file_id))
    await db.commit()  # a slow download must not hold a database connection
    return download_response(path, name)


@router.post("/applications/{application_id}/decision")
async def decide(application_id: int, body: DecisionBody, admin: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    """Accept, put on the waiting list or reject (with a note). Can be changed until enrolment."""
    await _commit(db, admissions.decide(db, application_id, admin, decision=body.decision, note=body.note or None,
                                              over_seats=body.over_seats))
    return {"id": application_id, "status": body.decision}


@router.post("/applications/{application_id}/enroll", dependencies=[Depends(require_face_engine)])
async def enroll(application_id: int, admin: User = Depends(manage_admissions), db: AsyncSession = Depends(get_db)):
    """Make an accepted applicant a student. ``setup_url``, to choose a password, is shown once."""
    return await _commit(db, admissions.enroll(db, application_id, admin))
