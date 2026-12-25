from typing import Optional, Set, Tuple

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import and_, select
from sqlalchemy.orm import selectinload
from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import ALL_PERMISSIONS, PERMISSIONS
from app.core.security import verify_token
from app.core.clock import utc_now
from app.models import User, Student, Admin, Teacher, ClassSchedule, UserSession
from app.services import audit_log
from app.services.term_service import teaching_term_ids

security = HTTPBearer()


# ---------------------------------------------------------------------------
# Role helpers
#
# ``User.role`` is a ``UserRole`` enum, so comparing it to a plain string
# (``user.role == "admin"``) is always False. Every role check must go through
# these helpers. "teacher" is accepted as an alias of the stored "faculty" role.
# ---------------------------------------------------------------------------

_ROLE_ALIASES = {"teacher": "faculty"}


def _normalize_role(role) -> str:
    if role is None:
        return ""
    value = getattr(role, "value", role)
    value = str(value).strip().lower()
    return _ROLE_ALIASES.get(value, value)


def role_of(user) -> str:
    """Return the user's role as a lowercase string ("admin", "faculty", "student", "guardian")."""
    return _normalize_role(getattr(user, "role", None))


def has_role(user, *roles) -> bool:
    """True if the user's role is one of ``roles`` (strings or UserRole members)."""
    if user is None:
        return False
    wanted = {_normalize_role(r) for r in roles}
    return role_of(user) in wanted


async def get_signed_in_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: AsyncSession = Depends(get_db)
) -> User:
    """Whoever is signed in, guardians too. Only for what anyone may do with their own sign-in
    (``routes/auth.py``); everything else uses ``get_current_user``."""
    token = credentials.credentials
    payload = verify_token(token)

    user_id_str: str = payload.get("sub")
    role: str = payload.get("role")

    if user_id_str is None or role is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials"
        )

    try:
        user_id = int(user_id_str)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID in token"
        )

    # Signed-in tokens name their session (``sid``): revoked or expired sessions stop at once.
    sid = payload.get("sid")
    row = (await db.execute(
        select(User, UserSession.expires_at, UserSession.revoked_at)
        .outerjoin(UserSession, and_(UserSession.id == str(sid or ""), UserSession.user_id == User.id))
        .where(User.id == user_id)
    )).first()
    user = row[0] if row else None

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user"
        )

    if sid is not None and (row.expires_at is None or row.revoked_at is not None or row.expires_at <= utc_now()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has ended"
        )

    # Ensure the role in the token matches the user's role in the database
    if role_of(user) != _normalize_role(role):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Role mismatch"
        )

    audit_log.set_actor(db, user)  # get_db is shared by the whole request
    return user


async def get_current_user(user: User = Depends(get_signed_in_user)) -> User:
    """The signed-in student, teacher or admin. Guardians are refused here, so an endpoint is closed
    to them unless it asks for ``get_current_guardian`` (``tests/test_guardians.py`` lists those)."""
    if has_role(user, "guardian"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not enough permissions")
    return user


async def get_current_guardian(user: User = Depends(get_signed_in_user)) -> User:
    """A signed-in guardian. Which students they see: ``services/guardians.py``."""
    if not has_role(user, "guardian"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not enough permissions")
    return user


def get_session_id(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    _user: User = Depends(get_signed_in_user),
) -> Optional[str]:
    """Session id of the caller's (already validated) token; ``None`` for tokens without one."""
    return verify_token(credentials.credentials).get("sid")


def require_roles(*roles):
    """Dependency factory: allow only users whose role is one of ``roles``."""
    allowed = tuple(sorted({_normalize_role(r) for r in roles}))

    async def _require_roles(current_user: User = Depends(get_current_user)) -> User:
        if not has_role(current_user, *allowed):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions"
            )
        return current_user

    _require_roles.__name__ = "require_roles_" + "_".join(allowed)
    _require_roles.__qualname__ = _require_roles.__name__
    return _require_roles


async def get_current_student(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
) -> Student:
    """Get current student (requires student role)."""
    if not has_role(current_user, "student"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions"
        )

    result = await db.execute(
        select(Student).where(Student.user_id == current_user.id)
    )
    student = result.scalar_one_or_none()

    if student is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student profile not found"
        )

    return student


async def get_current_admin(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
) -> Admin:
    """Get current admin (requires admin role)."""
    if not has_role(current_user, "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions"
        )

    result = await db.execute(
        select(Admin).where(Admin.user_id == current_user.id)
    )
    admin = result.scalar_one_or_none()

    if admin is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Admin profile not found"
        )

    return admin


def require_admin_role(current_user: User = Depends(get_current_user)) -> User:
    """Require admin role."""
    if not has_role(current_user, "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user


async def admin_permissions(db: AsyncSession, user: User) -> Set[str]:
    """What this admin may do (empty for other roles and for an admin without a profile)."""
    if not has_role(user, "admin"):
        return set()
    granted = (await db.execute(select(Admin.permissions).where(Admin.user_id == user.id))).scalar_one_or_none()
    return set(granted or ()) & set(ALL_PERMISSIONS)


async def ensure_permission(db: AsyncSession, user: User, permission: str) -> None:
    """403 ``permission_required`` unless ``user`` is an admin with ``permission``."""
    if not has_role(user, "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    if permission not in await admin_permissions(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "permission_required", "permission": permission,
                    "message": f"You don't have permission to {PERMISSIONS[permission]}."},
        )


def require_permission(permission: str):
    """Dependency factory: only admins who hold ``permission`` (see ``app.core.permissions``)."""
    async def _require_permission(
        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
    ) -> User:
        await ensure_permission(db, current_user, permission)
        return current_user

    _require_permission.permission = permission  # read by tests/test_route_guards.py
    return _require_permission


def require_staff(admin_permission: str):
    """Dependency factory: any teacher (handlers check what they teach), or an admin with the permission."""
    async def _require_staff(
        current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
    ) -> User:
        if not has_role(current_user, "teacher"):
            await ensure_permission(db, current_user, admin_permission)
        return current_user

    _require_staff.permission = admin_permission
    return _require_staff


def require_student_role(current_user: User = Depends(get_current_user)) -> User:
    """Require student role."""
    if not has_role(current_user, "student"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Student access required"
        )
    return current_user


async def get_current_teacher(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
) -> Teacher:
    """Get current teacher (requires teacher/faculty role)."""
    if not has_role(current_user, "faculty"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not enough permissions"
        )

    result = await db.execute(
        select(Teacher).options(selectinload(Teacher.user)).where(Teacher.user_id == current_user.id)
    )
    teacher = result.scalar_one_or_none()

    if teacher is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Teacher profile not found"
        )

    return teacher


def require_teacher_role(current_user: User = Depends(get_current_user)) -> User:
    """Require teacher/faculty role."""
    if not has_role(current_user, "faculty"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Teacher access required"
        )
    return current_user


def require_admin_or_teacher(current_user: User = Depends(get_current_user)) -> User:
    """Require either admin or teacher role."""
    if not has_role(current_user, "admin", "faculty"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin or teacher access required"
        )
    return current_user


# Preferred name; same dependency.
require_teacher_or_admin = require_admin_or_teacher


def debug_tools_enabled() -> bool:
    """Debug/test endpoints are only served when the app runs with DEBUG on."""
    return bool(getattr(settings, "debug", False))


def require_debug_admin(current_user: User = Depends(get_current_user)) -> User:
    """Admin-only access to debug/test endpoints, and only when DEBUG is enabled.

    When DEBUG is off the endpoint answers 404 so it is indistinguishable from
    a route that does not exist.
    """
    if not debug_tools_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The requested resource was not found"
        )
    if not has_role(current_user, "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
    return current_user


# ---------------------------------------------------------------------------
# Ownership / scope helpers
# ---------------------------------------------------------------------------

async def get_student_for_user(db: AsyncSession, user: User) -> Optional[Student]:
    """Return the Student profile belonging to ``user`` (or None)."""
    result = await db.execute(select(Student).where(Student.user_id == user.id))
    return result.scalars().first()


async def get_teacher_for_user(db: AsyncSession, user: User) -> Optional[Teacher]:
    """Return the Teacher profile belonging to ``user`` (or None)."""
    result = await db.execute(select(Teacher).where(Teacher.user_id == user.id))
    return result.scalars().first()


async def get_teacher_cohorts(db: AsyncSession, teacher_id: int) -> Set[Tuple[int, int]]:
    """(faculty_id, semester) pairs the teacher teaches now (Rule §9: past timetables don't count)."""
    result = await db.execute(
        select(ClassSchedule.faculty_id, ClassSchedule.semester)
        .where(ClassSchedule.teacher_id == teacher_id, ClassSchedule.term_id.in_(await teaching_term_ids(db)))
        .distinct()
    )
    return {(row[0], row[1]) for row in result.all()}


async def teacher_teaches_student(db: AsyncSession, teacher_id: int, student: Student) -> bool:
    """True if the teacher teaches the student's cohort now."""
    if student.faculty_id is None or student.semester is None:
        return False
    result = await db.execute(
        select(ClassSchedule.id)
        .where(
            ClassSchedule.teacher_id == teacher_id,
            ClassSchedule.faculty_id == student.faculty_id,
            ClassSchedule.semester == student.semester,
            ClassSchedule.term_id.in_(await teaching_term_ids(db)),
        )
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def resolve_student_scope(
    current_user: User,
    student_id: Optional[int],
    db: AsyncSession,
) -> Optional[int]:
    """Return the student id (students.id) the caller may read.

    - student: only themselves. ``student_id=None`` resolves to their own id;
      any other id -> 403.
    - admin: any student; ``None`` stays ``None`` (caller decides what "all" means).
    - teacher (faculty): students in a cohort (faculty_id + semester) they teach in the
      timetable in use; otherwise 403. ``None`` stays ``None``.
    - anything else: 403.
    """
    if has_role(current_user, "admin"):
        return student_id

    if has_role(current_user, "student"):
        own = await get_student_for_user(db, current_user)
        if own is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Student profile not found"
            )
        if student_id is not None and int(student_id) != own.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to view this student's data"
            )
        return own.id

    if has_role(current_user, "faculty"):
        if student_id is None:
            return None
        teacher = await get_teacher_for_user(db, current_user)
        if teacher is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Teacher profile not found"
            )
        result = await db.execute(select(Student).where(Student.id == student_id))
        student = result.scalars().first()
        if student is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Student not found"
            )
        if not await teacher_teaches_student(db, teacher.id, student):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to view this student's data"
            )
        return student.id

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not enough permissions"
    )


def client_ip(request: Request) -> str:
    """The address a request came from, for limits on people who aren't signed in."""
    # Behind a reverse proxy, run uvicorn with --proxy-headers or every client shares one address.
    return (request.client.host if request.client else "unknown")[:45]


def require_face_engine():
    """503 ``face_engine_unavailable`` when the InsightFace models failed to load (the engine
    singleton is ``None``). Add to every endpoint that runs face models."""
    from app.services import insightface_service as engine_module

    if getattr(engine_module, "insightface_service", None) is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "face_engine_unavailable",
                    "message": "Face recognition is temporarily unavailable. Please contact an administrator.",
                    "details": {}},
        )
