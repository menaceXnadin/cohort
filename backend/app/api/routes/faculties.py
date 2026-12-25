from fastapi import APIRouter, HTTPException, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, or_
from sqlalchemy.exc import IntegrityError
from app.services import audit_log
from app.core.database import get_db
from app.models import AdmissionPlace, Application, Faculty, Fee, Student, Subject, AttendanceRecord, AcademicEvent, ClassSchedule, ClassSession, Assignment, CourseMaterial, Exam, ResultSheet, StudentCohortPeriod
from app.models.notifications import EnhancedNotification
from app.schemas import FacultyCreate, FacultyOut, FacultyUpdate
from app.api.dependencies import require_admin_role, require_permission
from app.core import permissions

router = APIRouter(prefix="/faculties", tags=["faculties"])


@router.get("/", response_model=list[FacultyOut])
async def get_faculties(db: AsyncSession = Depends(get_db)):
    # Public catalogue (names/codes only); used by forms before role-specific data loads.
    result = await db.execute(select(Faculty))
    return result.scalars().all()


@router.post("/", response_model=FacultyOut)
async def create_faculty(
    faculty: FacultyCreate,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_permission(permissions.MANAGE_ACADEMICS)),
):
    # Validate faculty name uniqueness
    existing = await db.execute(select(Faculty.id).where(Faculty.name == faculty.name).limit(1))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=400, detail="Faculty name already exists")

    # Validate faculty code format (4 uppercase letters)
    code = faculty.code.upper().strip()
    if len(code) != 4 or not code.isalpha():
        raise HTTPException(status_code=400, detail="Faculty code must be exactly 4 letters")

    # Validate faculty code uniqueness
    existing = await db.execute(select(Faculty.id).where(Faculty.code == code).limit(1))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=400, detail=f"Faculty code '{code}' already exists")

    new_faculty = Faculty(
        name=faculty.name,
        code=code,
        description=faculty.description
    )
    db.add(new_faculty)
    await db.commit()
    await db.refresh(new_faculty)
    return new_faculty


@router.patch("/{faculty_id}", response_model=FacultyOut)
async def update_faculty(
    faculty_id: int,
    body: FacultyUpdate,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_permission(permissions.MANAGE_ACADEMICS)),
):
    """Set how many semesters the faculty has; students in the last one graduate at promotion."""
    faculty = await db.get(Faculty, faculty_id)
    if not faculty:
        raise HTTPException(status_code=404, detail="Faculty not found")
    faculty.duration_semesters = body.duration_semesters
    await db.commit()
    await db.refresh(faculty)
    return faculty


async def _attendance_reference_count(db: AsyncSession, faculty_id: int) -> int:
    """Attendance records whose student is in the faculty OR whose subject belongs to it.

    Counted as three disjoint, index-driven parts instead of one ``student IN (...) OR subject
    IN (...)`` filter (which forces a sequential scan of the whole table):

    1. records of the faculty's students (``idx_attendance_student_date``);
    2. session records of the faculty's subjects whose student is in another faculty (via
       ``class_sessions`` -> ``idx_attendance_session_id``; a record's ``subject_id`` always
       equals its session's, enforced by ``fk_attendance_session_snapshot``);
    3. legacy records without a session for the faculty's subjects, student in another faculty.
    """
    def other_faculty_student():
        return ~(
            select(Student.id)
            .where(Student.id == AttendanceRecord.student_id, Student.faculty_id == faculty_id)
            .exists()
        )

    own_students = (
        select(func.count())
        .select_from(AttendanceRecord)
        .join(Student, Student.id == AttendanceRecord.student_id)
        .where(Student.faculty_id == faculty_id)
    )
    other_students_sessions = (
        select(func.count())
        .select_from(AttendanceRecord)
        .join(ClassSession, ClassSession.id == AttendanceRecord.session_id)
        .join(Subject, Subject.id == ClassSession.subject_id)
        .where(Subject.faculty_id == faculty_id, other_faculty_student())
    )
    other_students_legacy = (
        select(func.count())
        .select_from(AttendanceRecord)
        .join(Subject, Subject.id == AttendanceRecord.subject_id)
        .where(AttendanceRecord.session_id.is_(None), Subject.faculty_id == faculty_id, other_faculty_student())
    )
    total = 0
    for stmt in (own_students, other_students_sessions, other_students_legacy):
        total += int((await db.execute(stmt)).scalar() or 0)
    return total


async def _faculty_references(db: AsyncSession, faculty_id: int) -> dict:
    """Count everything that references a faculty (directly or via its subjects/students)."""

    async def scalar(stmt) -> int:
        return int((await db.execute(stmt)).scalar() or 0)

    subject_ids = select(Subject.id).where(Subject.faculty_id == faculty_id)

    return {
        "students": await scalar(
            select(func.count(Student.id)).where(Student.faculty_id == faculty_id)
        ),
        "former_students": await scalar(
            select(func.count(func.distinct(StudentCohortPeriod.student_id)))
            .where(StudentCohortPeriod.faculty_id == faculty_id)
        ),
        "subjects": await scalar(
            select(func.count(Subject.id)).where(Subject.faculty_id == faculty_id)
        ),
        "class_schedules": await scalar(
            select(func.count(ClassSchedule.id)).where(
                or_(
                    ClassSchedule.faculty_id == faculty_id,
                    ClassSchedule.subject_id.in_(subject_ids),
                )
            )
        ),
        "attendance_records": await _attendance_reference_count(db, faculty_id),
        "result_sheets": await scalar(
            select(func.count(ResultSheet.id)).where(
                or_(ResultSheet.faculty_id == faculty_id, ResultSheet.subject_id.in_(subject_ids))
            )
        ),
        "exams": await scalar(
            select(func.count(Exam.id)).where(or_(Exam.faculty_id == faculty_id, Exam.subject_id.in_(subject_ids)))
        ),
        "course_materials": await scalar(
            select(func.count(CourseMaterial.id)).where(
                or_(CourseMaterial.faculty_id == faculty_id, CourseMaterial.subject_id.in_(subject_ids))
            )
        ),
        "assignments": await scalar(
            select(func.count(Assignment.id)).where(
                or_(Assignment.faculty_id == faculty_id, Assignment.subject_id.in_(subject_ids))
            )
        ),
        "fees": await scalar(select(func.count(Fee.id)).where(Fee.faculty_id == faculty_id)),
        "applications": await scalar(select(func.count(Application.id)).where(Application.faculty_id == faculty_id)),
        "admission_rounds": await scalar(select(func.count(AdmissionPlace.id)).where(AdmissionPlace.faculty_id == faculty_id)),
        "academic_events": await scalar(
            select(func.count(AcademicEvent.id)).where(
                or_(
                    AcademicEvent.faculty_id == faculty_id,
                    AcademicEvent.subject_id.in_(subject_ids),
                )
            )
        ),
        "notifications": await scalar(
            select(func.count(EnhancedNotification.id)).where(
                EnhancedNotification.target_faculty_id == faculty_id
            )
        ),
    }


def _blocking(refs: dict, force: bool) -> dict:
    """References that prevent deletion.

    Never deletable: students, attendance history, calendar events and targeted
    notifications (deleting would cascade students/attendance or silently re-scope
    events to every faculty). With force=true, unused subjects and schedules are
    removed together with the empty faculty.
    """
    hard = {k: refs[k] for k in ("students", "former_students", "attendance_records", "result_sheets", "exams", "course_materials", "assignments", "fees", "applications", "admission_rounds", "academic_events", "notifications") if refs[k]}
    if not force:
        hard.update({k: refs[k] for k in ("subjects", "class_schedules") if refs[k]})
    return hard


@router.get("/{faculty_id}/cascade-preview")
async def get_cascade_preview(
    faculty_id: int,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_admin_role),
):
    """
    Preview what deleting this faculty would do.

    A faculty that has students, attendance history, calendar events or targeted
    notifications cannot be deleted (409). An otherwise empty faculty can be deleted
    with force=true, which also removes its unused subjects and class schedules.
    """
    faculty = await db.get(Faculty, faculty_id)
    if not faculty:
        raise HTTPException(status_code=404, detail="Faculty not found")

    refs = await _faculty_references(db, faculty_id)
    blockers = _blocking(refs, force=True)
    can_delete = not blockers

    if can_delete:
        warning = (
            f"Deleting this faculty will also remove {refs['subjects']} unused subjects and "
            f"{refs['class_schedules']} class schedules."
            if refs["subjects"] or refs["class_schedules"] else None
        )
    else:
        warning = "This faculty cannot be deleted while it has " + ", ".join(
            f"{count} {name.replace('_', ' ')}" for name, count in blockers.items()
        ) + "."

    return {
        "faculty_id": faculty_id,
        "faculty_name": faculty.name,
        "faculty_code": faculty.code,
        "will_delete": {
            "students": 0,
            "subjects": refs["subjects"] if can_delete else 0,
            "attendance_records": 0,
            "class_schedules": refs["class_schedules"] if can_delete else 0,
        },
        "will_orphan": {
            "academic_events": 0,
        },
        "references": refs,
        "blockers": blockers,
        "can_delete": can_delete,
        "is_safe_to_delete": can_delete,
        "warning": warning,
    }


@router.delete("/{faculty_id}")
async def delete_faculty(
    faculty_id: int,
    force: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user=Depends(require_permission(permissions.MANAGE_ACADEMICS)),
):
    """
    Delete a faculty (admin only).

    - 409 if the faculty has students, attendance history, calendar events or
      targeted notifications (never cascaded).
    - 409 without force=true if it still has subjects or class schedules.
    - force=true deletes only the empty faculty plus its unused subjects/schedules.
    """
    faculty = await db.get(Faculty, faculty_id)
    if not faculty:
        raise HTTPException(status_code=404, detail="Faculty not found")

    refs = await _faculty_references(db, faculty_id)
    blockers = _blocking(refs, force=force)
    if blockers:
        only_catalogue = set(blockers) <= {"subjects", "class_schedules"}
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Cannot delete faculty that is still in use",
                "student_count": refs["students"],
                "references": refs,
                "blockers": blockers,
                "suggestion": (
                    "Use force=true to also delete its unused subjects and schedules"
                    if only_catalogue else
                    "Transfer its students and keep faculties with attendance history; deletion never removes students or attendance"
                ),
            },
        )

    faculty_name = faculty.name
    subject_ids = select(Subject.id).where(Subject.faculty_id == faculty_id)
    try:
        # Core DELETEs in dependency order; no ORM cascades are involved.
        await audit_log.delete_rows(
            db, ClassSchedule, or_(ClassSchedule.faculty_id == faculty_id, ClassSchedule.subject_id.in_(subject_ids)))
        await audit_log.delete_rows(db, Subject, Subject.faculty_id == faculty_id)
        await audit_log.delete_rows(db, Faculty, Faculty.id == faculty_id)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Cannot delete faculty: other records still reference it or its subjects",
                "student_count": refs["students"],
            },
        )

    return {
        "success": True,
        "message": f"Faculty '{faculty_name}' deleted successfully",
        "deleted_students": 0,
        "deleted_subjects": refs["subjects"],
        "deleted_class_schedules": refs["class_schedules"],
    }
