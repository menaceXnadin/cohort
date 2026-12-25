from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from app.core.clock import utc_now
from app.core.database import get_db
from app.core.security import aget_password_hash, averify_password
from app.core.config import settings
from app.models import User, Student, PasswordResetToken
from app.schemas import (
    LoginRequest, Token, User as UserSchema,
    StudentCreate, Student as StudentSchema,
    PasswordChangeRequest, PasswordResetRequest, PasswordResetConfirm, PasswordResetResponse
)
from app.api.dependencies import (
    admin_permissions, client_ip, ensure_permission, get_session_id, get_signed_in_user, has_role, require_admin_role,
    require_permission, role_of,
)
from app.core import permissions
from app.services import audit_log, auth_sessions, email_outbox

router = APIRouter(prefix="/auth", tags=["authentication"])

#: Whoever can reset a password can take the account over, so it needs the permission for that role.
_RESET_PERMISSION = {"student": permissions.MANAGE_STUDENTS, "faculty": permissions.MANAGE_TEACHERS,
                     "admin": permissions.MANAGE_ADMINS, "guardian": permissions.MANAGE_STUDENTS}


async def _signed_in_user(db: AsyncSession, user: User) -> UserSchema:
    out = UserSchema.model_validate(user)
    if has_role(user, "admin"):
        granted = await admin_permissions(db, user)
        out.permissions = [p for p in permissions.ALL_PERMISSIONS if p in granted]
    return out


def _too_many_attempts(retry_after: int) -> HTTPException:
    minutes = max(1, round(retry_after / 60))
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Too many failed attempts. Try again in about {minutes} minute{'' if minutes == 1 else 's'}.",
        headers={"Retry-After": str(retry_after)},
    )


@router.post("/login", response_model=Token)
async def login(
    login_data: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db)
):
    """Sign in: returns an access token bound to a new session. Repeated failures get 429."""
    email_key, ip = login_data.email.strip().lower(), client_ip(request)
    retry_after = await auth_sessions.login_retry_after(db, email_key, ip)
    if retry_after is not None:
        raise _too_many_attempts(retry_after)

    user = (await db.execute(select(User).where(User.email == login_data.email))).scalar_one_or_none()
    if not await averify_password(login_data.password, user.hashed_password if user else None):
        await auth_sessions.record_login_failure(db, email_key, ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive"
        )

    await auth_sessions.clear_login_failures(db, email_key, ip)
    session_id = await auth_sessions.start_session(db, user)
    await db.commit()
    return Token(
        access_token=auth_sessions.access_token_for(user, session_id),
        user=await _signed_in_user(db, user)
    )

@router.post("/register-student", response_model=StudentSchema)
async def register_student(
    student_data: StudentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.MANAGE_STUDENTS))
):
    """Register a new student (admin only)."""
    if not student_data.user.password:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="This older endpoint needs a password; POST /api/students/ doesn't")
    # Check if email already exists
    result = await db.execute(select(User).where(User.email == student_data.user.email))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered"
        )
    
    # Check if student ID already exists
    result = await db.execute(select(Student).where(Student.student_id == student_data.student_id))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Student ID already exists"
        )
    
    # Create user
    user = User(
        email=student_data.user.email,
        full_name=student_data.user.full_name,
        hashed_password=await aget_password_hash(student_data.user.password),
        role="student"  # FIXED: Correct indentation
    )
    db.add(user)
    await db.flush()  # Get user ID
    
    # Create student profile
    student = Student(
        user_id=user.id,
        student_id=student_data.student_id,
        faculty=student_data.faculty,
        year=student_data.year,
        phone_number=student_data.phone_number,
        emergency_contact=student_data.emergency_contact
    )
    db.add(student)
    await db.commit()
    await db.refresh(student)
    
    return StudentSchema.from_orm(student)

@router.get("/me", response_model=UserSchema)
async def get_current_user_info(
    current_user: User = Depends(get_signed_in_user),
    db: AsyncSession = Depends(get_db)
):
    """Get current user information."""
    return await _signed_in_user(db, current_user)

@router.post("/logout")
async def logout(
    session_id: str | None = Depends(get_session_id),
    db: AsyncSession = Depends(get_db)
):
    """End this session: its access tokens stop working immediately."""
    if session_id:
        await auth_sessions.revoke_session(db, session_id)
        await db.commit()
    return {"message": "Successfully logged out"}

@router.post("/refresh-token", response_model=Token)
async def refresh_token(
    current_user: User = Depends(get_signed_in_user),
    session_id: str | None = Depends(get_session_id),
    db: AsyncSession = Depends(get_db)
):
    """New access token for the same session (which keeps its original end date)."""
    if not session_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in again")
    return Token(
        access_token=auth_sessions.access_token_for(current_user, session_id),
        user=await _signed_in_user(db, current_user)
    )


@router.post("/change-password")
async def change_password(
    body: PasswordChangeRequest,
    request: Request,
    current_user: User = Depends(get_signed_in_user),
    session_id: str | None = Depends(get_session_id),
    db: AsyncSession = Depends(get_db)
):
    """Change your own password. Signs out every other session. Wrong guesses share the login throttle."""
    email_key, ip = current_user.email.lower(), client_ip(request)
    retry_after = await auth_sessions.login_retry_after(db, email_key, ip)
    if retry_after is not None:
        raise _too_many_attempts(retry_after)
    if not await averify_password(body.current_password, current_user.hashed_password):
        await auth_sessions.record_login_failure(db, email_key, ip)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    if body.new_password == body.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a different password")
    current_user.hashed_password = await aget_password_hash(body.new_password)
    await auth_sessions.revoke_user_sessions(db, current_user.id, keep=session_id)
    await email_outbox.enqueue(db, email_outbox.PASSWORD_CHANGED, current_user.id)
    await db.commit()
    return {"success": True, "message": "Password changed. Other devices have been signed out."}


async def _unused_reset_tokens(db: AsyncSession, user_id: int) -> list[PasswordResetToken]:
    return list((await db.execute(
        select(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.is_used.is_(False))
    )).scalars().all())


@router.post("/forgot-password", response_model=PasswordResetResponse)
async def forgot_password(
    request: PasswordResetRequest,
    db: AsyncSession = Depends(get_db)
):
    """Public password reset request; always answers the same, whether or not the account exists.

    With email on, the user is sent a link (at most three an hour); links already out keep working.
    With email off, the request goes on the admins' list.

    While a request or an admin-issued link is still valid, asking again changes nothing. Otherwise
    anyone who knows the email could keep cancelling the link the admin sent.
    """
    import asyncio
    start_time = utc_now()
    normalized_email = request.email.strip().lower()
    user = (await db.execute(
        select(User).where(func.lower(User.email) == normalized_email)
    )).scalars().first()
    if user and email_outbox.enabled():
        if user.is_active:
            await email_outbox.enqueue_password_reset(db, user.id)
            await db.commit()
    elif user:
        existing = [t for t in await _unused_reset_tokens(db, user.id) if t.purpose == "reset"]
        if not any(t.expires_at > start_time for t in existing):
            for t in existing:
                t.is_used = True
            db.add(auth_sessions.new_reset_token(user.id)[0])
            await db.commit()
    # Constant response time padding (basic side-channel noise)
    elapsed = (utc_now() - start_time).total_seconds()
    if elapsed < 0.25:
        await asyncio.sleep(0.25 - elapsed)
    if email_outbox.enabled():
        return PasswordResetResponse(success=True, delivery="email",
                                     message="If the account exists, a reset link is on its way to that address.")
    return PasswordResetResponse(success=True, delivery="admin",
                                 message="If the account exists, a reset request was recorded.")

@router.post("/admin/generate-reset-link", response_model=PasswordResetResponse)
async def admin_generate_reset_link(
    request: PasswordResetRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_role)
):
    """Issue a fresh link (earlier unused ones stop working). The link is returned once; only its
    hash is stored. Needs the permission to manage that kind of account."""
    normalized_email = request.email.strip().lower()
    user = (await db.execute(
        select(User).where(func.lower(User.email) == normalized_email)
    )).scalars().first()
    if not user:
        return PasswordResetResponse(success=False, message="User not found")
    await ensure_permission(db, current_user, _RESET_PERMISSION[role_of(user)])
    for t in await _unused_reset_tokens(db, user.id):
        t.is_used = True
    row, raw = auth_sessions.new_reset_token(user.id)
    db.add(row)
    await audit_log.record(db, "reset_link_issued", user)
    await db.commit()
    return PasswordResetResponse(success=True, message="Reset link generated", reset_token=raw,
                                 reset_url=auth_sessions.reset_url(raw))

@router.get("/admin/reset-requests")
async def admin_list_reset_requests(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_role)
):
    """Open reset requests the caller may answer. ``token`` is always null: links are shown only
    once, by ``generate-reset-link``."""
    granted = await admin_permissions(db, current_user)
    roles = [role for role, permission in _RESET_PERMISSION.items() if permission in granted]
    now = utc_now()
    result = await db.execute(
        select(PasswordResetToken, User)
        .join(User, PasswordResetToken.user_id == User.id)
        .where(PasswordResetToken.is_used == False, PasswordResetToken.purpose == "reset", User.role.in_(roles))
        .order_by(PasswordResetToken.created_at.desc())
    )
    rows = result.all()
    out = []
    for token, user in rows:
        expired = now > token.expires_at
        out.append({
            "id": token.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role.value,
            "created_at": token.created_at.isoformat(),
            "expires_at": token.expires_at.isoformat(),
            "expired": expired,
            "token": None,
        })
    return {"success": True, "requests": out}

@router.post("/reset-password", response_model=PasswordResetResponse)
async def reset_password(
    request: PasswordResetConfirm,
    db: AsyncSession = Depends(get_db)
):
    """
    Reset password using a valid reset token.
    """
    
    # Find the reset token
    result = await db.execute(
        select(PasswordResetToken)
        .where(PasswordResetToken.token == auth_sessions.hash_reset_token(request.token))
        .where(PasswordResetToken.is_used == False)
        .with_for_update()  # one token, one use, even when submitted twice at once
    )
    token_record = result.scalar_one_or_none()
    
    if not token_record:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token"
        )
    
    # Check if token is expired
    if utc_now() > token_record.expires_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset token has expired. Please request a new one."
        )
    
    # Get the user
    result = await db.execute(
        select(User).where(User.id == token_record.user_id)
    )
    user = result.scalar_one_or_none()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Update password
    audit_log.set_actor(db, user)  # nobody is signed in here; the link stands for its owner
    user.hashed_password = await aget_password_hash(request.new_password)
    await auth_sessions.revoke_user_sessions(db, user.id)
    
    # Every other link of this account ends too: a set-up link would stay valid for days
    for other in await _unused_reset_tokens(db, user.id):
        other.is_used = True
    token_record.is_used = True
    await email_outbox.enqueue(db, email_outbox.PASSWORD_CHANGED, user.id)
    
    await db.commit()
    
    return PasswordResetResponse(
        success=True,
        message="Password has been reset successfully. You can now login with your new password."
    )
