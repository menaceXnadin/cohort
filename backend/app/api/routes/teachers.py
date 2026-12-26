"""
Teacher Management API Routes
Handles teacher registration, profile management, and listing.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from app.services import account_setup, audit_log, auth_sessions, teacher_import
from app.services.domain_errors import DomainError
from sqlalchemy.orm import selectinload
from typing import List, Optional
from app.core.clock import app_today
from app.core.database import get_db
from app.services.class_sessions import studying_on
from app.models import User, Teacher, UserRole, Faculty, ClassSchedule, Subject, Student
from app.schemas import CsvFile, CsvImport, TeacherCreate, TeacherCreated, Teacher as TeacherSchema, TeacherPage, TeacherSelfUpdate, TeacherUpdate, TeacherAssignmentResponse, TeacherAssignmentCreate
from app.api.dependencies import get_current_user, has_role, require_admin_role, require_permission
from app.core import permissions
from app.api.routes.schedules import find_schedule_conflicts
from app.services.term_service import get_timetable_term

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/teachers", tags=["Teachers"])


async def _timetable_term_id(db: AsyncSession, term_id: Optional[int]) -> Optional[int]:
    if term_id is not None:
        return term_id
    term = await get_timetable_term(db)
    return term.id if term else None


async def _teacher_or_404(db: AsyncSession, teacher_id: int) -> Teacher:
    teacher = await db.get(Teacher, teacher_id)
    if teacher is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Teacher not found")
    return teacher


async def _teacher_schedule_conflict(db: AsyncSession, teacher_id: int, schedule: ClassSchedule):
    """The first other active timetable row of ``teacher_id`` on the same weekday and in the same
    term whose time range overlaps ``schedule`` (Rule §9 teacher double-booking), as a conflict dict from the shared
    ``schedules.find_schedule_conflicts`` helper, or None. Only active rows count, so an inactive
    ``schedule`` never conflicts (its re-activation is checked by the schedules routes)."""
    if schedule.is_active is False:
        return None
    conflicts = await find_schedule_conflicts(
        db,
        term_id=schedule.term_id,
        day_of_week=schedule.day_of_week,
        start_time=schedule.start_time,
        end_time=schedule.end_time,
        faculty_id=None,
        semester=None,
        classroom=None,
        teacher_id=teacher_id,
        exclude_id=schedule.id,
    )
    return next((c for c in conflicts if c["type"] == "teacher"), None)


@router.post("/", response_model=TeacherCreated, status_code=status.HTTP_201_CREATED)
async def create_teacher(
    teacher_data: TeacherCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.MANAGE_TEACHERS))
):
    """
    Create a new teacher account (Admin only). Without ``user.password`` they choose their own with ``setup_url``.
    Race condition protection: Uses retry mechanism for concurrent teacher creation.
    """
    # Check if email already exists
    result = await db.execute(select(User).where(User.email == teacher_data.user.email))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    # If teacher_id was provided manually, ensure it is unique
    if teacher_data.teacher_id:
        result = await db.execute(select(Teacher).where(Teacher.teacher_id == teacher_data.teacher_id))
        if result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Teacher ID already exists"
            )
    
    # Verify faculty exists if provided
    if teacher_data.faculty_id:
        result = await db.execute(select(Faculty).where(Faculty.id == teacher_data.faculty_id))
        if not result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Faculty not found"
            )
    
    # Retry logic for handling concurrent teacher creation
    max_retries = 3
    for attempt in range(max_retries):
        try:
            # Create user
            user = User(
                email=teacher_data.user.email,
                full_name=teacher_data.user.full_name,
                hashed_password=await account_setup.first_password_hash(teacher_data.user.password),
                role=UserRole.faculty,
                is_active=True
            )
            db.add(user)
            await db.flush()
            
            # Determine teacher_id (auto-generate if not provided)
            new_teacher_id = teacher_data.teacher_id or await teacher_import.next_teacher_id(db)

            # Create teacher profile
            teacher = Teacher(
                user_id=user.id,
                teacher_id=new_teacher_id,
                name=teacher_data.name,
                faculty_id=teacher_data.faculty_id,
                department=teacher_data.department,
                phone_number=teacher_data.phone_number,
                office_location=teacher_data.office_location
            )
            db.add(teacher)
            link = None if teacher_data.user.password else await account_setup.new_link(db, user)
            await db.commit()
            await db.refresh(teacher)
            
            # Eagerly load user relationship to avoid lazy-loading issues
            result = await db.execute(
                select(Teacher).options(selectinload(Teacher.user)).where(Teacher.id == teacher.id)
            )
            teacher = result.scalar_one()
            
            return TeacherCreated.model_validate(teacher).model_copy(update=account_setup.link_fields(link))
            
        except Exception as e:
            await db.rollback()
            
            # Check if it's a unique constraint violation on teacher_id
            error_msg = str(e).lower()
            if "unique" in error_msg and "teacher_id" in error_msg and attempt < max_retries - 1:
                # Retry with a new ID
                logger.warning(f"Teacher ID collision detected, retrying... (attempt {attempt + 1})")
                continue
            else:
                # Re-raise if it's not a teacher_id collision or we're out of retries
                logger.exception("Failed to create teacher")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to create teacher"
                )
    
    # If we exhausted all retries
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Failed to create teacher after multiple attempts due to high concurrent load"
    )


def _visible_teacher(teacher: Teacher, viewer: User) -> TeacherSchema:
    """The directory entry; the phone number only for admins and the teacher themselves."""
    out = TeacherSchema.model_validate(teacher)
    if not (has_role(viewer, "admin") or teacher.user_id == viewer.id):
        out.phone_number = None
    return out


@router.post("/import/check")
async def check_import(
    body: CsvFile,
    _: User = Depends(require_permission(permissions.MANAGE_TEACHERS)),
    db: AsyncSession = Depends(get_db)
):
    """What importing this CSV text would do; changes nothing."""
    try:
        return (await teacher_import.plan(db, body.csv)).to_dict()
    except DomainError as err:
        raise err.to_http_exception()


@router.post("/import")
async def import_teachers(
    body: CsvImport,
    _: User = Depends(require_permission(permissions.MANAGE_TEACHERS)),
    db: AsyncSession = Depends(get_db)
):
    """Create every new teacher of the file, or nobody. The set-up links are returned only here."""
    try:
        result = await teacher_import.run(db, body.csv, expected=body.expected)
        await db.commit()
        return result
    except DomainError as err:
        await db.rollback()
        raise err.to_http_exception()


@router.get("/", response_model=List[TeacherSchema])
async def list_teachers(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    faculty_id: int = None,
    search: str = Query("", max_length=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    List all teachers. Can filter by faculty_id. `search` matches names and teacher IDs of active teachers.
    """
    query = select(Teacher).options(selectinload(Teacher.user))
    
    if faculty_id:
        query = query.where(Teacher.faculty_id == faculty_id)
    
    if search.strip():
        query = query.join(User, User.id == Teacher.user_id).where(
            User.is_active.isnot(False),
            or_(Teacher.name.icontains(search.strip(), autoescape=True),
                Teacher.teacher_id.icontains(search.strip(), autoescape=True)))
    query = query.order_by(Teacher.id).offset(skip).limit(limit)
    result = await db.execute(query)
    return [_visible_teacher(t, current_user) for t in result.scalars().all()]


@router.get("/list", response_model=TeacherPage)
async def list_teachers_page(
    search: str = Query("", max_length=100),
    faculty_id: Optional[int] = None,
    removed: bool = False,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    _: User = Depends(require_admin_role),
    db: AsyncSession = Depends(get_db)
):
    """One page of the teachers by name: ``{total, items}``. ``search`` looks in the name, teacher ID,
    email and department. Removed teachers are listed only with ``removed=true``, which lists nobody else."""
    where = [User.is_active.is_(False) if removed else User.is_active.isnot(False)]
    if term := search.strip():
        where.append(or_(*(c.icontains(term, autoescape=True)
                           for c in (Teacher.name, Teacher.teacher_id, User.email, Teacher.department))))
    if faculty_id is not None:
        where.append(Teacher.faculty_id == faculty_id)

    def matching(what):
        return what.select_from(Teacher).join(User, User.id == Teacher.user_id).where(*where)

    total = (await db.execute(matching(select(func.count())))).scalar_one()
    rows = await db.execute(matching(select(Teacher)).options(selectinload(Teacher.user))
                            .order_by(Teacher.name, Teacher.id).offset(skip).limit(limit))
    return {"total": total, "items": rows.scalars().all()}


@router.get("/me", response_model=TeacherSchema)
async def get_current_teacher(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Get current teacher's profile.
    """
    if not has_role(current_user, "faculty"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not a teacher account"
        )
    
    result = await db.execute(
        select(Teacher).options(selectinload(Teacher.user)).where(Teacher.user_id == current_user.id)
    )
    teacher = result.scalar_one_or_none()
    
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher profile not found"
        )
    
    return teacher


@router.get("/{teacher_id}", response_model=TeacherSchema)
async def get_teacher(
    teacher_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Get a specific teacher by ID.
    """
    result = await db.execute(
        select(Teacher).options(selectinload(Teacher.user)).where(Teacher.id == teacher_id)
    )
    teacher = result.scalar_one_or_none()
    
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher not found"
        )
    
    return _visible_teacher(teacher, current_user)


def _apply_teacher_update(teacher: Teacher, teacher_update: TeacherUpdate) -> None:
    """Copy the sent fields onto the teacher; a new ``name`` also renames the login
    (``users.full_name``), which is the name the rest of the app shows."""
    update_data = teacher_update.model_dump(exclude_unset=True)
    name = update_data.pop("name", None)
    if name is not None:
        name = name.strip()
        if not name:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Name cannot be empty")
        teacher.name = name
        if teacher.user is not None:
            teacher.user.full_name = name
    for field, value in update_data.items():
        setattr(teacher, field, value)


@router.put("/me", response_model=TeacherSchema)
async def update_current_teacher(
    teacher_update: TeacherSelfUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Update your own contact details (phone, office). Everything else is admin-only.
    """
    if not has_role(current_user, "faculty"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not a teacher account"
        )
    
    result = await db.execute(
        select(Teacher).options(selectinload(Teacher.user)).where(Teacher.user_id == current_user.id)
    )
    teacher = result.scalar_one_or_none()
    
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher profile not found"
        )
    
    for field, value in teacher_update.model_dump(exclude_unset=True).items():
        setattr(teacher, field, value)
    
    await db.commit()
    
    # Re-fetch with eager loading
    result = await db.execute(
        select(Teacher).options(selectinload(Teacher.user)).where(Teacher.id == teacher.id)
    )
    teacher = result.scalar_one()
    
    return teacher


@router.put("/{teacher_id}", response_model=TeacherSchema)
async def update_teacher(
    teacher_id: int,
    teacher_update: TeacherUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.MANAGE_TEACHERS))
):
    """
    Update a teacher's profile (Admin only).
    """
    result = await db.execute(
        select(Teacher).options(selectinload(Teacher.user)).where(Teacher.id == teacher_id)
    )
    teacher = result.scalar_one_or_none()
    
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher not found"
        )
    
    # Verify faculty exists if updating
    if teacher_update.faculty_id:
        result = await db.execute(select(Faculty).where(Faculty.id == teacher_update.faculty_id))
        if not result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Faculty not found"
            )
    
    _apply_teacher_update(teacher, teacher_update)
    
    await db.commit()
    
    # Re-fetch with eager loading
    result = await db.execute(
        select(Teacher).options(selectinload(Teacher.user)).where(Teacher.id == teacher.id)
    )
    teacher = result.scalar_one()
    
    return teacher


@router.delete("/{teacher_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_teacher(
    teacher_id: int,
    hard: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.MANAGE_TEACHERS))
):
    """Remove a teacher: their login is deactivated and they are signed out everywhere. The profile,
    their classes and everything they recorded stay; ``POST .../restore`` undoes it.
    ``hard=true`` deletes the teacher and the login for good; 409 when they marked attendance or other
    records need them.
    """
    teacher = await _teacher_or_404(db, teacher_id)
    user_id = teacher.user_id

    if not hard:
        (await db.get(User, user_id)).is_active = False
        await auth_sessions.revoke_user_sessions(db, user_id)
        await db.commit()
        return None

    try:
        # Core DELETEs (no ORM cascades): class_schedules.teacher_id is SET NULL by the DB.
        await audit_log.delete_rows(db, Teacher, Teacher.id == teacher_id)
        await audit_log.delete_rows(db, User, User.id == user_id)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Other records need this teacher, so they can only be removed, not deleted")
    return None


@router.post("/{teacher_id}/restore")
async def restore_teacher(
    teacher_id: int,
    _: User = Depends(require_permission(permissions.MANAGE_TEACHERS)),
    db: AsyncSession = Depends(get_db)
):
    """Bring back a removed teacher. They sign in with their old password."""
    teacher = await _teacher_or_404(db, teacher_id)
    (await db.get(User, teacher.user_id)).is_active = True
    await db.commit()
    return {"id": teacher_id, "is_active": True}


@router.get("/stats/count")
async def get_teacher_count(
    faculty_id: int = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_role)
):
    """
    Counts of the current and the removed teachers, optionally of one faculty (Admin only).
    """
    query = (select(func.count().filter(User.is_active.isnot(False)), func.count().filter(User.is_active.is_(False)))
             .select_from(Teacher).join(User, User.id == Teacher.user_id))
    
    if faculty_id:
        query = query.where(Teacher.faculty_id == faculty_id)
    
    total, removed = (await db.execute(query)).one()
    
    return {"total_teachers": total, "removed": removed, "faculty_id": faculty_id}


@router.get("/{teacher_id}/assignments", response_model=List[TeacherAssignmentResponse])
async def get_teacher_assignments(
    teacher_id: int,
    term_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_role)
):
    """
    Get a teacher's subject assignments in the timetable in use, or in ``term_id`` (Admin only).
    Returns ClassSchedule entries where this teacher is assigned.
    """
    result = await db.execute(
        select(Teacher).where(Teacher.id == teacher_id)
    )
    teacher = result.scalar_one_or_none()
    
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher not found"
        )
    
    term_id = await _timetable_term_id(db, term_id)
    # Get all ClassSchedules assigned to this teacher
    schedules_query = select(ClassSchedule).options(
        selectinload(ClassSchedule.subject),
        selectinload(ClassSchedule.faculty)
    ).where(
        ClassSchedule.teacher_id == teacher_id,
        ClassSchedule.term_id == term_id
    ).order_by(
        ClassSchedule.day_of_week,
        ClassSchedule.start_time
    )
    
    schedules_result = await db.execute(schedules_query)
    schedules = schedules_result.scalars().all()
    
    # Build response with student counts
    assignments = []
    for schedule in schedules:
        # Count students in this faculty/semester
        student_count_query = select(func.count(Student.id)).where(
            Student.faculty_id == schedule.faculty_id,
            Student.semester == schedule.semester, studying_on(app_today())
        )
        student_count_result = await db.execute(student_count_query)
        student_count = student_count_result.scalar_one()
        
        assignments.append(TeacherAssignmentResponse(
            id=schedule.id,
            subject_id=schedule.subject_id,
            subject_name=schedule.subject.name if schedule.subject else "Unknown",
            subject_code=schedule.subject.code if schedule.subject else "N/A",
            faculty_id=schedule.faculty_id,
            faculty_name=schedule.faculty.name if schedule.faculty else "Unknown",
            semester=schedule.semester,
            day_of_week=schedule.day_of_week.value,
            start_time=schedule.start_time.strftime("%H:%M"),
            end_time=schedule.end_time.strftime("%H:%M"),
            classroom=schedule.classroom,
            academic_year=schedule.academic_year,
            student_count=student_count,
            time_slot_display=schedule.time_slot_display
        ))
    
    return assignments


@router.post("/{teacher_id}/assignments", response_model=TeacherAssignmentResponse)
async def assign_teacher_to_subject(
    teacher_id: int,
    assignment_data: TeacherAssignmentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.MANAGE_TEACHERS))
):
    """
    Assign teacher to a subject by updating ClassSchedule.teacher_id (Admin only).
    """
    # Verify teacher exists
    teacher_result = await db.execute(
        select(Teacher).where(Teacher.id == teacher_id)
    )
    teacher = teacher_result.scalar_one_or_none()
    
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher not found"
        )
    
    if (await db.get(User, teacher.user_id)).is_active is False:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This teacher was removed. Restore them before giving them classes.")

    # Get the schedule
    schedule_result = await db.execute(
        select(ClassSchedule).options(
            selectinload(ClassSchedule.subject),
            selectinload(ClassSchedule.faculty)
        ).where(ClassSchedule.id == assignment_data.schedule_id)
    )
    schedule = schedule_result.scalar_one_or_none()
    
    if not schedule:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Class schedule not found"
        )
    
    # Check if already assigned to another teacher
    if schedule.teacher_id and schedule.teacher_id != teacher_id:
        # Get the current teacher's name
        current_teacher_result = await db.execute(
            select(Teacher).where(Teacher.id == schedule.teacher_id)
        )
        current_teacher = current_teacher_result.scalar_one_or_none()
        teacher_name = current_teacher.name if current_teacher else "Another teacher"
        
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This class is already assigned to {teacher_name}. Please unassign them first."
        )
    
    # Reject a teacher double-booking (Rule §9): another ACTIVE timetable row of this teacher
    # on the same weekday whose time range overlaps (a.start < b.end and b.start < a.end).
    # The teacher row is locked so two concurrent assignments for one teacher serialize.
    await db.execute(select(Teacher.id).where(Teacher.id == teacher_id).with_for_update())
    conflict = await _teacher_schedule_conflict(db, teacher_id, schedule)
    if conflict is not None:
        subject_name = (await db.execute(
            select(Subject.name).where(Subject.id == conflict["subject_id"])
        )).scalar() or "another class"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{teacher.name} already teaches {subject_name} on {schedule.day_of_week.value.capitalize()} "
                f"{conflict['start_time']}-{conflict['end_time']}, which overlaps "
                f"this class ({schedule.start_time.strftime('%H:%M')}-{schedule.end_time.strftime('%H:%M')})."
            ),
        )

    # Assign teacher to schedule
    schedule.teacher_id = teacher_id
    await db.commit()
    await db.refresh(schedule)
    
    # Count students
    student_count_query = select(func.count(Student.id)).where(
        Student.faculty_id == schedule.faculty_id,
        Student.semester == schedule.semester, studying_on(app_today())
    )
    student_count_result = await db.execute(student_count_query)
    student_count = student_count_result.scalar_one()
    
    return TeacherAssignmentResponse(
        id=schedule.id,
        subject_id=schedule.subject_id,
        subject_name=schedule.subject.name if schedule.subject else "Unknown",
        subject_code=schedule.subject.code if schedule.subject else "N/A",
        faculty_id=schedule.faculty_id,
        faculty_name=schedule.faculty.name if schedule.faculty else "Unknown",
        semester=schedule.semester,
        day_of_week=schedule.day_of_week.value,
        start_time=schedule.start_time.strftime("%H:%M"),
        end_time=schedule.end_time.strftime("%H:%M"),
        classroom=schedule.classroom,
        academic_year=schedule.academic_year,
        student_count=student_count,
        time_slot_display=schedule.time_slot_display
    )


@router.delete("/{teacher_id}/assignments/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_teacher_assignment(
    teacher_id: int,
    schedule_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.MANAGE_TEACHERS))
):
    """
    Remove teacher from a subject assignment by setting ClassSchedule.teacher_id = NULL (Admin only).
    """
    # Verify teacher exists
    teacher_result = await db.execute(
        select(Teacher).where(Teacher.id == teacher_id)
    )
    teacher = teacher_result.scalar_one_or_none()
    
    if not teacher:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher not found"
        )
    
    # Get the schedule
    schedule_result = await db.execute(
        select(ClassSchedule).where(ClassSchedule.id == schedule_id)
    )
    schedule = schedule_result.scalar_one_or_none()
    
    if not schedule:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Class schedule not found"
        )
    
    # Verify this teacher is assigned to this schedule
    if schedule.teacher_id != teacher_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This teacher is not assigned to this class schedule"
        )
    
    # Unassign teacher
    schedule.teacher_id = None
    await db.commit()
    
    return None


@router.get("/schedules/unassigned", response_model=List[TeacherAssignmentResponse])
async def get_unassigned_schedules(
    faculty_id: int = None,
    semester: int = None,
    term_id: Optional[int] = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_role)
):
    """
    Get class schedules in the timetable in use (or ``term_id``) that don't have a teacher yet (Admin only).
    Useful for the "Add Assignment" dialog.
    """
    term_id = await _timetable_term_id(db, term_id)
    query = select(ClassSchedule).options(
        selectinload(ClassSchedule.subject),
        selectinload(ClassSchedule.faculty)
    ).where(
        ClassSchedule.term_id == term_id,
        ClassSchedule.teacher_id.is_(None),
        ClassSchedule.is_active == True
    )
    
    if faculty_id:
        query = query.where(ClassSchedule.faculty_id == faculty_id)
    if semester:
        query = query.where(ClassSchedule.semester == semester)
    
    query = query.order_by(
        ClassSchedule.faculty_id,
        ClassSchedule.semester,
        ClassSchedule.day_of_week,
        ClassSchedule.start_time
    )
    
    result = await db.execute(query)
    schedules = result.scalars().all()
    
    # Build response
    unassigned = []
    for schedule in schedules:
        # Count students
        student_count_query = select(func.count(Student.id)).where(
            Student.faculty_id == schedule.faculty_id,
            Student.semester == schedule.semester, studying_on(app_today())
        )
        student_count_result = await db.execute(student_count_query)
        student_count = student_count_result.scalar_one()
        
        unassigned.append(TeacherAssignmentResponse(
            id=schedule.id,
            subject_id=schedule.subject_id,
            subject_name=schedule.subject.name if schedule.subject else "Unknown",
            subject_code=schedule.subject.code if schedule.subject else "N/A",
            faculty_id=schedule.faculty_id,
            faculty_name=schedule.faculty.name if schedule.faculty else "Unknown",
            semester=schedule.semester,
            day_of_week=schedule.day_of_week.value,
            start_time=schedule.start_time.strftime("%H:%M"),
            end_time=schedule.end_time.strftime("%H:%M"),
            classroom=schedule.classroom,
            academic_year=schedule.academic_year,
            student_count=student_count,
            time_slot_display=schedule.time_slot_display
        ))
    
    return unassigned
