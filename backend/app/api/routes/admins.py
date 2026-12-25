"""Administrators and what they may change (permissions: ``app.core.permissions``)."""
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.dependencies import get_current_admin, require_permission
from app.core import permissions
from app.core.database import get_db
from app.models import Admin, User, UserRole
from app.schemas import Admin as AdminSchema, AdminCreate, AdminCreated, AdminUpdate
from app.services import account_setup, auth_sessions

router = APIRouter(prefix="/admins", tags=["admin management"])

manage_admins = require_permission(permissions.MANAGE_ADMINS)

#: For callers that create an admin without saying what they may do.
DEFAULT_PERMISSIONS = [permissions.MANAGE_STUDENTS, permissions.MANAGE_TEACHERS,
                       permissions.MANAGE_ACADEMICS, permissions.MANAGE_ATTENDANCE]


def _bad_request(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=message)


async def _load(db: AsyncSession, admin_id: int) -> Admin:
    admin = (await db.execute(
        select(Admin).options(selectinload(Admin.user)).where(Admin.id == admin_id)
    )).scalar_one_or_none()
    if admin is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin not found")
    return admin


async def _save(db: AsyncSession, admin: Admin) -> Admin:
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _bad_request("That email or admin ID is already in use")
    await db.refresh(admin)
    await db.refresh(admin, ["user"])
    await db.refresh(admin.user)  # its updated_at is set by the database
    return admin


@router.get("/", response_model=List[AdminSchema])
async def get_all_admins(
    skip: int = 0,
    limit: int = 100,
    _user: User = Depends(manage_admins),
    db: AsyncSession = Depends(get_db),
):
    """All administrators, deactivated ones included (``user.is_active``)."""
    return (await db.execute(
        select(Admin).options(selectinload(Admin.user)).order_by(Admin.name, Admin.id).offset(skip).limit(limit)
    )).scalars().all()


@router.get("/me", response_model=AdminSchema)
async def get_current_admin_info(
    current_admin: Admin = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """The caller's own profile and permissions."""
    await db.refresh(current_admin, ["user"])
    return current_admin


@router.get("/{admin_id}", response_model=AdminSchema)
async def get_admin(admin_id: int, _user: User = Depends(manage_admins), db: AsyncSession = Depends(get_db)):
    return await _load(db, admin_id)


@router.post("/", response_model=AdminCreated)
async def create_admin(
    data: AdminCreate,
    _user: User = Depends(manage_admins),
    db: AsyncSession = Depends(get_db),
):
    """Create an administrator. Without ``user.password`` they choose their own with ``setup_url``."""
    email = data.user.email
    if (await db.execute(select(User.id).where(func.lower(User.email) == email.lower()))).first():
        raise _bad_request("Email already registered")
    if data.admin_id and (await db.execute(select(Admin.id).where(Admin.admin_id == data.admin_id))).first():
        raise _bad_request("Admin ID already exists")
    user = User(email=email, full_name=data.name, role=UserRole.admin, is_active=True,
                hashed_password=await account_setup.first_password_hash(data.user.password))
    db.add(user)
    await db.flush()  # one commit for login + profile: never leave an admin login without a profile
    admin = Admin(user_id=user.id, admin_id=data.admin_id or f"ADM-U{user.id}", name=data.name,
                  department=data.department,
                  permissions=DEFAULT_PERMISSIONS if data.permissions is None else data.permissions)
    db.add(admin)
    link = None if data.user.password else await account_setup.new_link(db, user)
    created = AdminCreated.model_validate(await _save(db, admin))
    return created.model_copy(update=account_setup.link_fields(link))


@router.put("/{admin_id}", response_model=AdminSchema)
async def update_admin(
    admin_id: int,
    data: AdminUpdate,
    current_user: User = Depends(manage_admins),
    db: AsyncSession = Depends(get_db),
):
    """Change the fields that are sent. You can't change your own permissions or switch off your own
    login, so there is always someone left who can manage administrators."""
    admin = await _load(db, admin_id)
    own = admin.user_id == current_user.id
    if data.permissions is not None and set(data.permissions) != set(admin.permissions or ()):
        if own:
            raise _bad_request("You can't change your own permissions. Ask another administrator.")
        admin.permissions = data.permissions
    if data.is_active is not None and data.is_active != admin.user.is_active:
        if own:
            raise _bad_request("You can't deactivate your own account")
        admin.user.is_active = data.is_active
        if not data.is_active:
            await auth_sessions.revoke_user_sessions(db, admin.user_id)
    if data.admin_id and data.admin_id != admin.admin_id:
        if (await db.execute(select(Admin.id).where(Admin.admin_id == data.admin_id))).first():
            raise _bad_request("Admin ID already exists")
        admin.admin_id = data.admin_id
    if data.name:
        admin.name = admin.user.full_name = data.name
    if data.department is not None:
        admin.department = data.department
    return await _save(db, admin)


@router.delete("/{admin_id}")
async def delete_admin(
    admin_id: int,
    current_user: User = Depends(manage_admins),
    db: AsyncSession = Depends(get_db),
):
    """Deactivate an administrator. The account is kept, because attendance and the change log refer
    to it; ``PUT`` with ``is_active: true`` brings it back."""
    admin = await _load(db, admin_id)
    if admin.user_id == current_user.id:
        raise _bad_request("Cannot delete your own admin account")
    admin.user.is_active = False
    await auth_sessions.revoke_user_sessions(db, admin.user_id)
    await db.commit()
    return {"message": "Admin deactivated successfully"}
