import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, EmailStr, Field, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, or_, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from typing import List, Literal, Optional
from datetime import date, datetime
from app.core.clock import app_today, utc_now
from app.core.database import get_db
from app.models import Student, StudentNote, User, Faculty, AttendanceRecord
from app.schemas import Student as StudentSchema, StudentCreate, StudentUpdate
from app.api.dependencies import (
    ensure_permission, get_current_user, get_teacher_cohorts, get_teacher_for_user, has_role,
    require_admin_role, require_face_engine, require_permission, require_staff, require_teacher_or_admin, resolve_student_scope,
)
from app.core import permissions
from app.services import account_setup, audit_log, auth_sessions, cohort_history, face_enrollment, face_store, student_import, student_photos
from app.services.domain_errors import DomainError
from app.utils import generate_student_id

logger = logging.getLogger(__name__)

_EMAIL = TypeAdapter(EmailStr)  # an invalid stored email would break that user's sign-in

router = APIRouter(prefix="/students", tags=["students"])

async def _visible_students(db: AsyncSession, user: User) -> list:
    """WHERE conditions: admins see all students, teachers the cohorts they teach, students themselves."""
    if has_role(user, "admin"):
        return []
    if has_role(user, "student"):
        return [Student.user_id == user.id]
    if has_role(user, "teacher"):
        teacher = await get_teacher_for_user(db, user)
        cohorts = await get_teacher_cohorts(db, teacher.id) if teacher else set()
        return [tuple_(Student.faculty_id, Student.semester).in_(sorted(cohorts))]
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not enough permissions")


def _student_out(student: Student) -> dict:
    user = student.user
    return {
        "id": student.id,
        "name": user.full_name if user else "Unknown",
        "email": user.email if user else "unknown@example.com",
        "student_id": student.student_id,
        "faculty": student.faculty_rel.name if student.faculty_rel else (student.faculty or "Unknown Faculty"),
        "faculty_id": student.faculty_id,
        "semester": student.semester,
        "year": student.year,
        "batch": student.batch,
        "graduated_on": student.graduated_on.isoformat() if student.graduated_on else None,
        "phone_number": student.phone_number or "",
        "emergency_contact": student.emergency_contact or "",
        "profile_image_url": student.profile_image_url,
        "photo_at": student.photo_at.isoformat() if student.photo_at else None,
        **face_store.face_fields(student),  # face_encoding is always None (§8)
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role.value if hasattr(user.role, "value") else user.role,
            "is_active": user.is_active,
        } if user else None,
    }


@router.get("/")
async def get_all_students(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """List students by id: admins see all, teachers the cohorts they teach, students only
    themselves. Screens use ``/students/list``, which can search and says how many there are."""
    visible = await _visible_students(db, current_user)
    rows = await db.execute(
        select(Student).options(selectinload(Student.user), selectinload(Student.faculty_rel))
        .where(*visible).order_by(Student.id).offset(skip).limit(limit)
    )
    return [_student_out(s) for s in rows.scalars()]


_FACE_FILTERS = {
    "registered": Student.face_enrollment_status == "enrolled",
    "not_registered": Student.face_enrollment_status != "enrolled",
    "reset": Student.face_enrollment_status == "reset",
    "deleted": Student.face_enrollment_status == "deleted",
}
# A removed student keeps the profile and all records, but can't sign in and is on no register.
_REMOVED = User.is_active.is_(False)
_SORTS = {"name": User.full_name, "semester": Student.semester, "year": Student.year, "batch": Student.batch}


@router.get("/list")
async def list_students(
    search: str = Query("", max_length=100),
    faculty_id: Optional[int] = None,
    semester: List[int] = Query([], max_length=8),
    year: List[int] = Query([], max_length=8),
    batch: Optional[int] = None,
    face: Optional[Literal["registered", "not_registered", "reset", "deleted"]] = None,
    without_photo: bool = False,
    removed: bool = False,
    sort: Literal["name", "semester", "year", "batch"] = "name",
    descending: bool = False,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(require_teacher_or_admin),
    db: AsyncSession = Depends(get_db),
):
    """One page of the students the caller may see: ``{total, items}``. ``search`` looks in the
    name, student ID, email, phone number, faculty and batch. Removed students are listed only
    with ``removed=true``, which lists nobody else."""
    where = await _visible_students(db, current_user)
    where.append(_REMOVED if removed else User.is_active.isnot(False))
    if term := search.strip():
        # The few faculties are matched on their own, so that the scan of all students stays cheap.
        faculties = (await db.execute(select(Faculty.id).where(Faculty.name.icontains(term, autoescape=True)))).scalars().all()
        found = [c.icontains(term, autoescape=True) for c in (User.full_name, Student.student_id, User.email,
                                                              Student.phone_number)]
        if faculties:
            found.append(Student.faculty_id.in_(faculties))
        if re.fullmatch(r"[0-9]{4}", term):
            found.append(Student.batch == int(term))
        where.append(or_(*found))
    if faculty_id is not None:
        where.append(Student.faculty_id == faculty_id)
    if semester:
        where.append(Student.semester.in_(semester))
    if year:
        where.append(Student.year.in_(year))
    if batch is not None:
        where.append(Student.batch == batch)
    if face:
        where.append(_FACE_FILTERS[face])
    if without_photo:
        where.append(Student.photo_at.is_(None))

    def matching(what):
        return what.select_from(Student).join(User, User.id == Student.user_id).where(*where)

    total = (await db.execute(matching(select(func.count())))).scalar_one()
    order = _SORTS[sort].desc() if descending else _SORTS[sort].asc()
    rows = await db.execute(
        matching(select(Student)).options(selectinload(Student.user), selectinload(Student.faculty_rel))
        .order_by(order, User.full_name, Student.id).offset(skip).limit(limit))
    return {"total": total, "items": [_student_out(s) for s in rows.scalars()]}


@router.get("/summary")
async def summarize_students(
    current_user: User = Depends(require_teacher_or_admin),
    db: AsyncSession = Depends(get_db),
):
    """Counts of the students the caller may see: ``{total, without_face, without_photo, by_faculty,
    batches, removed}``. Removed students count only in ``removed``."""
    visible = await _visible_students(db, current_user)
    removed = func.coalesce(_REMOVED, False)
    rows = (await db.execute(
        select(Student.faculty_id, Student.batch, func.count().filter(~removed),
               func.count().filter(~removed, _FACE_FILTERS["not_registered"]), func.count().filter(removed),
               func.count().filter(~removed, Student.photo_at.is_(None)))
        .join(User, User.id == Student.user_id)
        .where(*visible).group_by(Student.faculty_id, Student.batch)
    )).all()
    by_faculty: dict = {}
    for faculty, _, count, *_ in rows:
        by_faculty[faculty] = by_faculty.get(faculty, 0) + count
    return {
        "total": sum(by_faculty.values()),
        "without_face": sum(r[3] for r in rows),
        "without_photo": sum(r[5] for r in rows),
        "by_faculty": [{"faculty_id": f, "count": n} for f, n in by_faculty.items() if n],
        "batches": sorted({r[1] for r in rows}, reverse=True),
        "removed": sum(r[4] for r in rows),
    }


class ImportFile(BaseModel):
    csv: str = Field(min_length=1, max_length=3_000_000)


class ImportRequest(ImportFile):
    expected: int = Field(ge=0)


@router.post("/import/check")
async def check_import(
    body: ImportFile,
    _: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """What importing this CSV text would do; changes nothing."""
    try:
        return (await student_import.plan(db, body.csv)).to_dict()
    except DomainError as err:
        raise err.to_http_exception()


@router.post("/import")
async def import_students(
    body: ImportRequest,
    _: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Create every new student of the file, or nobody. The set-up links are returned only here."""
    try:
        result = await student_import.run(db, body.csv, expected=body.expected)
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


class PhotoBody(BaseModel):
    photo: str = Field(max_length=3_000_000)  # base64, or a data: URL


class PhotoByCode(PhotoBody):
    student_id: str = Field(min_length=1, max_length=50)


async def _save_photo(db: AsyncSession, student: Student, data: str, actor: User) -> dict:
    student_pk = student.id
    try:
        photo = await student_photos.check(db, data)
        matches = await student_photos.save(db, student, photo, actor)
        await db.commit()
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()
    return {"id": student_pk, "photo_at": student.photo_at.isoformat(), "matches_registered_face": matches}


@router.post("/photos/check", dependencies=[Depends(require_face_engine)])
async def check_photo(
    body: PhotoBody,
    _: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Whether this picture can be a student's photo (one clear face, looking at the camera)."""
    try:
        await student_photos.check(db, body.photo)
    except DomainError as err:
        raise err.to_http_exception()
    return {"ok": True}


@router.post("/photos", dependencies=[Depends(require_face_engine)])
async def add_photo_by_code(
    body: PhotoByCode,
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Add or replace the photo of the student with this student ID (for many files at once)."""
    student = (await db.execute(
        select(Student).join(User, User.id == Student.user_id)
        .where(func.lower(Student.student_id) == body.student_id.strip().lower(), User.is_active.isnot(False))
    )).scalars().first()
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "student_not_found", "message": "No student has this student ID", "details": {}})
    return await _save_photo(db, student, body.photo, current_user)


@router.put("/{student_id}/photo", dependencies=[Depends(require_face_engine)])
async def set_photo(
    student_id: int,
    body: PhotoBody,
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Add or replace the student's photo. ``matches_registered_face`` is null without a registered face."""
    return await _save_photo(db, await _student_or_404(db, student_id), body.photo, current_user)


@router.get("/{student_id}/photo")
async def get_photo(
    student_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """The photo (JPEG): administrators, the student, and teachers of the student's class."""
    await resolve_student_scope(current_user, student_id, db)
    image = await student_photos.image_of(db, student_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "no_photo", "message": "This student has no photo", "details": {}})
    return Response(image, media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/{student_id}")
async def get_student(
    student_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific student by ID."""
    result = await db.execute(
        select(Student).options(
            selectinload(Student.user),
            selectinload(Student.faculty_rel)  # Eagerly load faculty
        ).where(Student.id == student_id)
    )
    student = result.scalar_one_or_none()
    
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )
    
    # Students: themselves. Teachers: cohorts they teach. Unknown roles: 403.
    await resolve_student_scope(current_user, student_id, db)
    
    return {
        "id": student.id,
        "student_id": student.student_id,
        "faculty": student.faculty_rel.name if student.faculty_rel else (student.faculty if hasattr(student, 'faculty') else "Unknown Faculty"),
        "faculty_id": student.faculty_id,
        "semester": student.semester,
        "year": student.year,
        "batch": student.batch,
        "graduated_on": student.graduated_on.isoformat() if student.graduated_on else None,
        "phone_number": student.phone_number,
        "emergency_contact": student.emergency_contact,
        "photo_at": student.photo_at.isoformat() if student.photo_at else None,
        "enrolled_on": student.enrolled_on.isoformat() if student.enrolled_on else None,
        "cohort_since": student.cohort_since.isoformat() if student.cohort_since else None,
        **face_store.face_fields(student),  # face_encoding is always None (§8)
        "user": {
            "id": student.user.id,
            "email": student.user.email,
            "full_name": student.user.full_name,
            "role": student.user.role.value if hasattr(student.user.role, 'value') else student.user.role,
            "is_active": student.user.is_active
        } if student.user else None
    }

@router.post("/", dependencies=[Depends(require_face_engine)])
async def create_student(
    student_data: StudentCreate,
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Create a new student (admin only). ``photo`` is compulsory: face registration is compared with it.
    Without ``user.password`` the student chooses their own with ``setup_url``."""
    
    # Admin only
    if not has_role(current_user, "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    # Check if email already exists
    result = await db.execute(select(User).where(User.email == student_data.user.email))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    # Auto-generate student ID if not provided
    if not student_data.student_id:
        try:
            generated_id = await generate_student_id(student_data.faculty_id, db)
            student_data.student_id = generated_id
        except Exception:
            logger.exception("Failed to generate a student ID")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to generate student ID"
            )
    else:
        # Check if manually provided student ID already exists
        result = await db.execute(select(Student).where(Student.student_id == student_data.student_id))
        if result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Student ID already exists"
            )
    
    try:
        photo = await student_photos.check(db, student_data.photo)
    except DomainError as err:
        raise err.to_http_exception()

    try:
        # Create user first
        user = User(
            email=student_data.user.email,
            full_name=student_data.user.full_name,
            hashed_password=await account_setup.first_password_hash(student_data.user.password),
            role="student"
        )
        db.add(user)
        await db.flush()  # Get the user ID
        
        # Get faculty information - faculty_id is required
        if not student_data.faculty_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Faculty selection is required"
            )
            
        faculty_result = await db.execute(select(Faculty).where(Faculty.id == student_data.faculty_id))
        faculty = faculty_result.scalar_one_or_none()
        if not faculty:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Faculty with ID {student_data.faculty_id} not found"
            )
        
        faculty_name = faculty.name
        
        # Create student profile
        student = Student(
            user_id=user.id,
            student_id=student_data.student_id,
            faculty=faculty_name,  # Set faculty name (required field)
            faculty_id=student_data.faculty_id,  # Set faculty_id (foreign key)
            semester=student_data.semester or 1,  # Add semester field
            year=student_data.year or 1,           # Keep year field
            batch=student_data.batch or app_today().year,  # Add batch field with current year default
            phone_number=student_data.phone_number,
            emergency_contact=student_data.emergency_contact
        )
        db.add(student)
        await db.flush()
        await student_photos.save(db, student, photo, current_user)
        link = None if student_data.user.password else await account_setup.new_link(db, user)
        await db.commit()
        await db.refresh(student)
        
        # Reload the student with faculty relationship
        await db.refresh(student, ["user", "faculty_rel"])
        
        response_data = {
            "id": student.id,
            "student_id": student.student_id,
            "faculty": student.faculty_rel.name if student.faculty_rel else "Unknown Faculty",
            "year": student.year,
            "phone_number": student.phone_number or "",
            "emergency_contact": student.emergency_contact or "",
            **face_store.face_fields(student),
            **account_setup.link_fields(link),
            "user": {
                "id": student.user.id,
                "email": student.user.email,
                "full_name": student.user.full_name,
                "role": student.user.role.value if hasattr(student.user.role, 'value') else student.user.role,
                "is_active": student.user.is_active
            }
        }
        return response_data
    except HTTPException:
        await db.rollback()
        raise
    except Exception:
        await db.rollback()
        logger.exception("Failed to create student")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create student"
        )

@router.get("/{student_id}/class-history")
async def get_class_history(
    student_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """The student's classes (faculty + semester): the current one, then earlier ones, newest first."""
    await resolve_student_scope(current_user, student_id, db)
    student = await db.get(Student, student_id)
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    return {"periods": await cohort_history.history(db, student)}


@router.put("/{student_id}")
async def update_student(
    student_id: int,
    student_data: dict,  # Changed from StudentUpdate to dict for more flexibility
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Update a student.

    - Admin: any field, with validation (semester 1-8, year 1-4, batch 2000-2100,
      existing faculty, unique student_id / email). Changing faculty or semester moves the
      student from today and keeps the old class in their history; with
      ``correct_mistake: true`` the old value is treated as never true.
    - Student: own profile only, contact fields only (phone_number,
      emergency_contact, profile_image_url). Sending a protected field with a
      *different* value is rejected with 403; unchanged values are ignored.
    - Teachers and anyone else: 403.
    """
    is_admin = has_role(current_user, "admin")
    is_student = has_role(current_user, "student")
    if not (is_admin or is_student):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions"
        )
    if is_admin:
        await ensure_permission(db, current_user, permissions.MANAGE_STUDENTS)
    if not isinstance(student_data, dict):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid update payload")

    result = await db.execute(
        select(Student).options(selectinload(Student.user)).where(Student.id == student_id)
    )
    student = result.scalar_one_or_none()

    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )

    if is_student and student.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions"
        )

    contact_fields = ['phone_number', 'emergency_contact', 'profile_image_url']
    admin_student_fields = ['faculty_id', 'semester', 'year', 'batch', 'student_id']
    admin_user_fields = ['full_name', 'email']

    if is_student:
        # Reject attempts to change protected fields; ignore unchanged echoes.
        user = student.user
        current_values = {
            'faculty_id': student.faculty_id,
            'faculty': student.faculty,
            'semester': student.semester,
            'year': student.year,
            'batch': student.batch,
            'student_id': student.student_id,
            'enrolled_on': getattr(student, 'enrolled_on', None),
            'full_name': user.full_name if user else None,
            'email': user.email if user else None,
            'role': 'student',
            'is_active': user.is_active if user else None,
        }
        changed = []
        for field, value in student_data.items():
            if field in contact_fields or field in ('id', 'user', 'name', 'user_id'):
                continue
            if field in current_values:
                current = current_values[field]
                if value not in (None, "") and str(value) != str(current):
                    changed.append(field)
        if changed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": "Students may only update their contact details",
                    "forbidden_fields": sorted(changed),
                }
            )
        for field in contact_fields:
            if field in student_data:
                setattr(student, field, student_data[field])
    else:
        # ---- Admin: validate first, then apply ----
        def as_int(field, lo, hi):
            value = student_data.get(field)
            if value is None or value == "":
                return None
            try:
                ivalue = int(value)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{field} must be an integer")
            if not (lo <= ivalue <= hi):
                raise HTTPException(status_code=400, detail=f"{field} must be between {lo} and {hi}")
            return ivalue

        semester = as_int('semester', 1, 8)
        year = as_int('year', 1, 4)
        batch = as_int('batch', 2000, 2100)

        faculty = None
        faculty_id = student_data.get('faculty_id')
        if faculty_id not in (None, ""):
            try:
                faculty_id = int(faculty_id)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="faculty_id must be an integer")
            faculty = (await db.execute(select(Faculty).where(Faculty.id == faculty_id))).scalar_one_or_none()
            if not faculty:
                raise HTTPException(status_code=400, detail=f"Faculty with ID {faculty_id} not found")
        else:
            faculty_id = None

        new_student_number = student_data.get('student_id')
        if new_student_number not in (None, "") and str(new_student_number) != student.student_id:
            dup = (await db.execute(
                select(Student.id).where(Student.student_id == str(new_student_number), Student.id != student.id).limit(1)
            )).scalar_one_or_none()
            if dup is not None:
                raise HTTPException(status_code=400, detail="Student ID already exists")
        else:
            new_student_number = None

        new_email = student_data.get('email')
        if new_email not in (None, "") and student.user and new_email != student.user.email:
            try:
                new_email = _EMAIL.validate_python(new_email)
            except ValidationError:
                raise HTTPException(status_code=400, detail="Enter a valid email address")
            dup = (await db.execute(
                select(User.id).where(User.email == new_email, User.id != student.user_id).limit(1)
            )).scalar_one_or_none()
            if dup is not None:
                raise HTTPException(status_code=400, detail="Email already registered")
        else:
            new_email = None

        # enrolled_on (admin only; null/"" clears it -> roster/metrics fall back to created_at)
        if 'enrolled_on' in student_data:
            raw_enrolled = student_data.get('enrolled_on')
            if raw_enrolled in (None, ""):
                student.enrolled_on = None
            else:
                try:
                    enrolled_on = raw_enrolled if isinstance(raw_enrolled, date) else date.fromisoformat(str(raw_enrolled)[:10])
                except ValueError:
                    raise HTTPException(status_code=400, detail="enrolled_on must be a date (YYYY-MM-DD)")
                if not (2000 <= enrolled_on.year <= 2100):
                    raise HTTPException(status_code=400, detail="enrolled_on must be between 2000 and 2100")
                student.enrolled_on = enrolled_on

        # Rule §3a: a class change (faculty or semester) starts today and the old class is remembered,
        # unless the admin says the old value was simply wrong.
        new_faculty_id = faculty.id if faculty is not None else student.faculty_id
        new_semester = semester if semester is not None else student.semester
        if 'graduated_on' in student_data and student_data['graduated_on'] is None:
            student.graduated_on = None  # undo a graduation
        if student_data.get('enrolled_on') and student.enrolled_on is not None:
            await cohort_history.move_first_start(db, student.id, student.enrolled_on)
        if (new_faculty_id, new_semester) != (student.faculty_id, student.semester):
            if student_data.get('correct_mistake') is True:
                student.faculty_id, student.semester = new_faculty_id, new_semester
            else:
                cohort_history.move_student(db, student, faculty_id=new_faculty_id, semester=new_semester,
                                            on=app_today(), actor_id=current_user.id)

        if year is not None:
            student.year = year
        if batch is not None:
            student.batch = batch
        if faculty is not None:
            student.faculty = faculty.name  # keep the legacy name column in sync
        if new_student_number is not None:
            student.student_id = str(new_student_number)
        for field in contact_fields:
            if field in student_data:
                setattr(student, field, student_data[field])

        user = student.user
        if user:
            if new_email is not None:
                user.email = new_email
            full_name = student_data.get('full_name')
            if full_name not in (None, ""):
                user.full_name = full_name

    try:
        await db.commit()
        await db.refresh(student)
    except Exception:
        await db.rollback()
        logger.exception("Failed to update student %s", student_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update student"
        )

    await db.refresh(student, ["user"])
    return {
        "id": student.id,
        "name": student.user.full_name if student.user else "Unknown",
        "email": student.user.email if student.user else "unknown@example.com",
        "student_id": student.student_id,
        "faculty": student.faculty,
        "semester": student.semester,
        "year": student.year,
        "batch": student.batch,
        "faculty_id": student.faculty_id,
        "enrolled_on": student.enrolled_on.isoformat() if student.enrolled_on else None,
        "cohort_since": student.cohort_since.isoformat() if student.cohort_since else None,
        "phone_number": student.phone_number,
        "emergency_contact": student.emergency_contact,
        **face_store.face_fields(student),
        "user": {
            "id": student.user.id,
            "email": student.user.email,
            "full_name": student.user.full_name,
            "role": student.user.role,
            "is_active": student.user.is_active
        } if student.user else None
    }

@router.delete("/{student_id}")
async def delete_student(
    student_id: int,
    hard: bool = False,
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Remove a student (admin only).

    Default: deactivate the student's login (users.is_active = false) and sign them out
    everywhere. Attendance history and the profile are kept; ``POST .../restore`` undoes it.
    hard=true: permanently delete the student and their user account, allowed only
    when the student has no attendance records (409 otherwise).
    """
    student = (await db.execute(select(Student).where(Student.id == student_id))).scalar_one_or_none()
    if not student:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found"
        )
    user_id = student.user_id

    if not hard:
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if user is not None:
            user.is_active = False
            await auth_sessions.revoke_user_sessions(db, user_id)
        await db.commit()
        return {
            "message": f"Student with ID {student_id} deactivated successfully",
            "deactivated": True,
            "deleted": False,
        }

    attendance_count = (await db.execute(
        select(func.count(AttendanceRecord.id)).where(AttendanceRecord.student_id == student_id)
    )).scalar() or 0
    if attendance_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Student has attendance history and cannot be permanently deleted; deactivate instead",
                "attendance_records": int(attendance_count),
            }
        )

    try:
        # Core DELETEs: no ORM cascades. Any other referencing row (marks, event
        # attendance, ...) makes the DB refuse, which we report as 409.
        await audit_log.delete_rows(db, Student, Student.id == student_id)
        await audit_log.delete_rows(db, User, User.id == user_id)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Student is referenced by other records and cannot be permanently deleted; deactivate instead"}
        )

    return {
        "message": f"Student with ID {student_id} deleted successfully",
        "deactivated": False,
        "deleted": True,
    }


@router.post("/{student_id}/restore")
async def restore_student(
    student_id: int,
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Bring back a removed student, in the class they were in. They sign in with their old password."""
    student = await _student_or_404(db, student_id)
    user = (await db.execute(select(User).where(User.id == student.user_id))).scalar_one()
    user.is_active = True
    await db.commit()
    return {"id": student.id, "is_active": True}


# ----------------------------------------------------------------- staff notes

class StudentNoteCreate(BaseModel):
    note: str = Field(..., max_length=5000)


def _note_out(n: StudentNote) -> dict:
    return {"id": n.id, "note": n.note, "author_name": n.author_name, "created_at": n.created_at.isoformat()}


@router.get("/{student_id}/notes")
async def list_student_notes(
    student_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: User = Depends(require_teacher_or_admin),
    db: AsyncSession = Depends(get_db)
):
    """Staff notes about a student, newest first (admins; teachers of the student's cohort)."""
    await resolve_student_scope(current_user, student_id, db)
    rows = (await db.execute(
        select(StudentNote).where(StudentNote.student_id == student_id)
        .order_by(StudentNote.created_at.desc(), StudentNote.id.desc()).offset(skip).limit(limit)
    )).scalars().all()
    return [_note_out(n) for n in rows]


@router.post("/{student_id}/notes", status_code=status.HTTP_201_CREATED)
async def add_student_note(
    student_id: int,
    body: StudentNoteCreate,
    current_user: User = Depends(require_staff(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Add a staff note. Notes can't be edited or deleted, and students never see them."""
    text = body.note.strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Write a note first")
    await resolve_student_scope(current_user, student_id, db)
    await _student_or_404(db, student_id)
    note = StudentNote(student_id=student_id, author_user_id=current_user.id,
                       author_name=current_user.full_name, note=text, created_at=utc_now())
    db.add(note)
    await db.commit()
    return _note_out(note)


# ------------------------------------------------------------------- face (§8)

class FaceResetRequest(BaseModel):
    reason: Optional[str] = None


async def _student_or_404(db: AsyncSession, student_id: int) -> Student:
    student = (await db.execute(select(Student).where(Student.id == student_id))).scalars().first()
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    return student


@router.post("/{student_id}/face/reset")
async def reset_student_face(
    student_id: int,
    body: Optional[FaceResetRequest] = None,
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS)),
    db: AsyncSession = Depends(get_db)
):
    """Admin: delete the student's face templates so they can enrol again (docs/system/face-verification.md §8).

    Body ``{reason}`` (required, at least 3 characters) -> 400 ``reason_required`` otherwise.
    """
    student = await _student_or_404(db, student_id)
    try:
        result = await face_enrollment.admin_reset_face(
            db, student=student, actor=current_user, reason=body.reason if body else None)
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()
    except Exception:
        await db.rollback()
        raise


@router.get("/{student_id}/face")
async def get_student_face(
    student_id: int,
    current_user: User = Depends(require_admin_role),
    db: AsyncSession = Depends(get_db)
):
    """Admin: the student's face enrolment status, templates (count, poses) and last 50 events."""
    student = await _student_or_404(db, student_id)
    return await face_enrollment.admin_face_info(db, student)
