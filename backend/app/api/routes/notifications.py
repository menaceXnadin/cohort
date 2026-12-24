import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, func, literal, update, desc
from sqlalchemy.dialects.postgresql import insert as pg_insert
from app.core.clock import app_today, utc_now

from app.core.database import get_db
from app.api.dependencies import get_current_user, get_student_for_user, has_role, require_admin_role, require_permission
from app.core import permissions
from app.models import User, Student, Admin, Faculty
from app.models.notifications import EnhancedNotification, NotificationReadReceipt, NotificationScope
from app.schemas.notifications import NotificationCreate, BulkNotificationResponse
from app.services import email_outbox
from app.services.class_sessions import studying_on

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["notifications"])

N = EnhancedNotification


async def _addressed_to(db: AsyncSession, user: User) -> list:
    """SQL conditions for the live notifications addressed to ``user``: the one definition behind
    the list, the inbox, reading and dismissing. Teachers and unknown roles have no inbox (403)."""
    reach = [N.scope == NotificationScope.global_scope, N.target_user_id == user.id]
    if has_role(user, "student"):
        student = await get_student_for_user(db, user)
        if student is None:
            raise HTTPException(status_code=403, detail="Access denied")
        reach.append(and_(
            N.scope == NotificationScope.faculty_specific,
            N.target_faculty_id == student.faculty_id,
            or_(N.target_semester.is_(None), N.target_semester == student.semester),
        ))
    elif not has_role(user, "admin"):
        raise HTTPException(status_code=403, detail="Access denied")
    return [N.is_active.is_(True), or_(N.expires_at.is_(None), N.expires_at > utc_now()), or_(*reach)]


async def _addressed_or_error(db: AsyncSession, notification_id: int, user: User) -> None:
    """404 when the notification doesn't exist, 403 when it isn't addressed to ``user``."""
    conditions = await _addressed_to(db, user)
    if not (await db.execute(select(N.id).where(N.id == notification_id, N.is_active.is_(True)))).scalar():
        raise HTTPException(status_code=404, detail="Notification not found")
    if not (await db.execute(select(N.id).where(N.id == notification_id, *conditions))).scalar():
        raise HTTPException(status_code=403, detail="Not authorized for this notification")


async def _save_receipt(db: AsyncSession, notification_id: int, user_id: int, *, dismiss: bool) -> None:
    """Record that the user read (and optionally dismissed) a notification; keeps earlier times."""
    now = utc_now()
    R = NotificationReadReceipt
    changes = {"read_at": func.coalesce(R.read_at, now)}
    if dismiss:
        changes["dismissed_at"] = func.coalesce(R.dismissed_at, now)
    await db.execute(
        pg_insert(R).values(notification_id=notification_id, user_id=user_id, read_at=now,
                            dismissed_at=now if dismiss else None)
        .on_conflict_do_update(index_elements=["notification_id", "user_id"], set_=changes)
    )
    await db.commit()


@router.get("/faculties")
async def get_faculties_for_notifications(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_role)
):
    """Faculties with their student counts, for choosing who to notify. Admin only."""
    rows = (await db.execute(
        select(Faculty.id, Faculty.name, Faculty.description, func.count(Student.id))
        .outerjoin(Student, Student.faculty_id == Faculty.id)
        .group_by(Faculty.id).order_by(Faculty.name)
    )).all()
    return [{"id": i, "name": name, "description": description or "", "student_count": count}
            for i, name, description, count in rows]


@router.get("/email-status")
async def get_email_status(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_admin_role)
):
    """Whether notifications can also be emailed, and how the queue is doing."""
    return await email_outbox.status(db)


@router.post("/", response_model=BulkNotificationResponse)
async def create_simple_notification(
    notification_data: NotificationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.SEND_NOTIFICATIONS))
):
    """Send a notification to everyone, one faculty (optionally one semester) or one user. Admin only."""
    data = notification_data.model_dump()
    send_email = data.pop("send_email")
    if send_email and not email_outbox.enabled():
        raise HTTPException(status_code=400, detail="Email isn't set up on this server")
    scope = data["scope"].value
    # A target is required by its scope and dropped for any other, so none is silently ignored.
    if scope == "faculty_specific":
        if data["target_faculty_id"] is None:
            raise HTTPException(status_code=400, detail="Choose a faculty for this notification")
        data["target_user_id"] = None
        where = [Student.faculty_id == data["target_faculty_id"], studying_on(app_today())]
        if data["target_semester"] is not None:
            where.append(Student.semester == data["target_semester"])
        recipients_count = (await db.execute(select(func.count(Student.id)).where(*where))).scalar_one()
        recipients = select(Student.user_id).where(*where)
    elif scope == "individual":
        if data["target_user_id"] is None:
            raise HTTPException(status_code=400, detail="Choose who should receive this notification")
        if not (await db.execute(select(User.id).where(User.id == data["target_user_id"]))).scalar():
            raise HTTPException(status_code=404, detail="Recipient not found")
        data["target_faculty_id"] = data["target_semester"] = None
        recipients_count = 1
        recipients = select(User.id).where(User.id == data["target_user_id"])
    else:
        data["target_faculty_id"] = data["target_semester"] = data["target_user_id"] = None
        recipients_count = (await db.execute(select(func.count(Student.id)))).scalar_one() + (
            await db.execute(select(func.count(Admin.id)))).scalar_one()
        recipients = select(Student.user_id).union_all(select(Admin.user_id))
    for key in ("type", "priority", "scope"):
        data[key] = data[key].value

    notification = EnhancedNotification(
        **data, sender_id=current_user.id, sender_name=current_user.full_name or current_user.email, is_active=True)
    emails_queued = 0
    try:
        db.add(notification)
        if send_email:
            await db.flush()
            emails_queued = await email_outbox.enqueue_notification(db, notification.id, recipients)
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Failed to create notification")
        raise HTTPException(status_code=500, detail="Failed to create notification")
    return BulkNotificationResponse(
        success=True,
        notification_id=notification.id,
        recipients_count=recipients_count,
        emails_queued=emails_queued,
        message=f"Notification '{notification.title}' created successfully and sent to {recipients_count} recipients"
    )


@router.get("/")
async def get_notifications(
    skip: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Notifications for the current user, newest first. Admins also see the ones they sent."""
    where = and_(*await _addressed_to(db, current_user))
    if has_role(current_user, "admin"):
        where = or_(where, and_(N.is_active.is_(True), N.sender_id == current_user.id))
    R = NotificationReadReceipt
    rows = (await db.execute(
        select(N, R.id, R.read_at)
        .outerjoin(R, and_(R.notification_id == N.id, R.user_id == current_user.id))
        .where(where).order_by(N.created_at.desc(), N.id.desc()).offset(skip).limit(limit)
    )).all()
    return [{
        "id": n.id,
        "title": n.title,
        "message": n.message,
        "type": n.type.value,
        "priority": n.priority.value,
        "scope": n.scope.value,
        "sender_id": n.sender_id,
        "sender_name": n.sender_name,
        "target_faculty_id": n.target_faculty_id,
        "target_semester": n.target_semester,
        "target_user_id": n.target_user_id,
        "action_url": n.action_url,
        "expires_at": n.expires_at.isoformat() if n.expires_at else None,
        "created_at": n.created_at.isoformat(),
        "updated_at": n.updated_at.isoformat(),
        "is_read": receipt_id is not None,
        "read_at": read_at.isoformat() if read_at else None,
    } for n, receipt_id, read_at in rows]


@router.put("/{notification_id}/read")
async def mark_notification_as_read(
    notification_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Mark a notification as read (same as ``POST /{id}/mark-read``)."""
    await _addressed_or_error(db, notification_id, current_user)
    await _save_receipt(db, notification_id, current_user.id, dismiss=False)
    return {"success": True, "message": f"Notification {notification_id} marked as read"}


@router.delete("/{notification_id}")
async def delete_notification(
    notification_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(permissions.SEND_NOTIFICATIONS))
):
    """Delete a notification for everyone. Admin only. To hide it for yourself, dismiss it."""
    notification = (await db.execute(select(N).where(N.id == notification_id))).scalar_one_or_none()
    if not notification:
        raise HTTPException(status_code=404, detail="Notification not found or access denied")
    await db.delete(notification)
    await db.commit()
    return {"success": True, "message": f"Notification {notification_id} deleted successfully"}


# ============================================================================
# INBOX ENDPOINTS (per-user read/clear without deletion)
# ============================================================================

@router.get("/inbox")
async def get_inbox(
    only_unread: bool = Query(True, description="Return only unread (not dismissed) notifications"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """
    Inbox for the current user (student/admin). Returns notifications relevant to this user
    (global, their faculty or class, or individual) excluding dismissed and expired ones.
    """
    
    conditions = await _addressed_to(db, current_user)

    # LEFT JOIN receipts for this user to evaluate read/dismiss state
    receipts_subq = (
        select(NotificationReadReceipt)
        .where(NotificationReadReceipt.user_id == current_user.id)
        .subquery()
    )
    
    # Base query
    query = (
        select(EnhancedNotification, receipts_subq.c.read_at, receipts_subq.c.dismissed_at)
        .outerjoin(receipts_subq, receipts_subq.c.notification_id == EnhancedNotification.id)
        .where(*conditions)
    )
    
    # Exclude dismissed always
    query = query.where(or_(receipts_subq.c.dismissed_at.is_(None)))
    
    # Filter only unread if requested
    if only_unread:
        query = query.where(or_(receipts_subq.c.read_at.is_(None)))
    
    query = query.order_by(desc(EnhancedNotification.created_at), desc(EnhancedNotification.id)).offset(skip).limit(limit)
    
    result = await db.execute(query)
    rows = result.all()
    
    def serialize_row(notif, read_at, dismissed_at):
        safe_payload = getattr(notif, "payload", None) if isinstance(getattr(notif, "payload", None), dict) else None
        return {
            "id": notif.id,
            "title": notif.title,
            "message": notif.message,
            "type": notif.type.value,
            "priority": notif.priority.value,
            "scope": notif.scope.value,
            "sender_name": notif.sender_name,
            "action_url": notif.action_url,
            "created_at": notif.created_at.isoformat(),
            "payload": safe_payload,
            "is_read": read_at is not None,
        }
    
    return [serialize_row(n, r, d) for (n, r, d) in rows]


@router.post("/{notification_id}/mark-read")
async def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Mark a notification as read for the current user (idempotent)."""
    await _addressed_or_error(db, notification_id, current_user)
    await _save_receipt(db, notification_id, current_user.id, dismiss=False)
    return {"success": True}


@router.post("/{notification_id}/dismiss")
async def dismiss_notification_for_user(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Hide a notification for the current user only (idempotent)."""
    await _addressed_or_error(db, notification_id, current_user)
    await _save_receipt(db, notification_id, current_user.id, dismiss=True)
    return {"success": True}


@router.post("/dismiss-all")
async def dismiss_all_notifications_for_user(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Dismiss everything in the current user's inbox."""
    conditions = await _addressed_to(db, current_user)
    now = utc_now()
    R = NotificationReadReceipt
    await db.execute(
        pg_insert(R).from_select(
            ["notification_id", "user_id", "read_at", "dismissed_at"],
            select(N.id, literal(current_user.id), literal(now), literal(now)).where(*conditions),
        ).on_conflict_do_nothing(index_elements=["notification_id", "user_id"])
    )
    await db.execute(
        update(R).where(R.user_id == current_user.id, R.dismissed_at.is_(None))
        .values(dismissed_at=now, read_at=func.coalesce(R.read_at, now))
    )
    await db.commit()
    return {"success": True}
