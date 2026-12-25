"""The photo the office keeps of each student (docs/system/face-verification.md §8b): the only
writer of ``student_photos``.

An administrator adds it, so it says who the account belongs to; face registration must match it.
It is saved as one small JPEG without the original's metadata. No face template is made from it
here: registration reads the picture again, after the student has given consent. Functions flush;
the caller commits.
"""
from __future__ import annotations

import asyncio
import base64
import io
from typing import Any, NamedTuple, Optional

import cv2
from PIL import Image
from sqlalchemy import select

from app.core.clock import app_now
from app.models import Student, StudentPhoto, User
from app.services import face_math, face_store
from app.services.domain_errors import DomainError
from app.services.face_images import FrameError, decode_frame, downscale
from app.services.face_policy import FacePolicy, get_face_policy
from app.services.insightface_service import insightface_service

MAX_SIDE = 800
MAX_SECONDARY_FACE_RATIO = 0.25

_PROBLEMS = {
    "no_face": "no face was found",
    "multiple_faces": "more than one face is visible",
    "too_small": "the face is too small",
    "too_blurry": "the face is blurry",
    "too_dark": "the face is too dark",
    "too_bright": "the face is too bright",
    "low_confidence": "the face is not clearly visible",
    "not_frontal": "the student is not looking straight at the camera",
}


class CheckedPhoto(NamedTuple):
    image: bytes
    embedding: list[float]  # only to compare with an existing registration; never stored


def _error(code: str, message: str, http_status: int = 422, **details: Any) -> DomainError:
    return DomainError(code, message, http_status=http_status, details=details)


def as_frame(image: bytes) -> str:
    """The stored picture in the form the face engine takes."""
    return base64.b64encode(image).decode("ascii")


def to_jpeg(data: str) -> bytes:
    """The picture (base64 or data URL) as it is kept."""
    try:
        picture = downscale(decode_frame(data), MAX_SIDE)
    except FrameError:
        raise _error("photo_unreadable", "This picture can't be read. Use a JPG or PNG photo.") from None
    out = io.BytesIO()
    Image.fromarray(cv2.cvtColor(picture, cv2.COLOR_BGR2RGB)).save(out, "JPEG", quality=88)
    return out.getvalue()


def _problems(result: dict[str, Any], policy: FacePolicy) -> list[str]:
    face = result.get("face")
    if not result.get("ok") or not face:
        return ["no_face"]
    issues = []
    if int(result.get("faces_detected") or 0) > 1 and float(result.get("secondary_face_ratio") or 0) > MAX_SECONDARY_FACE_RATIO:
        issues.append("multiple_faces")
    yaw = face.get("yaw")
    yaw = float(yaw) if yaw is not None else face_math.yaw_from_kps(face.get("kps"))
    if abs(yaw) > policy.head_turn_min_yaw:
        issues.append("not_frontal")
    issues += face_math.quality_issues(
        face, min_detection_score=policy.min_detection_score, min_face_size_px=policy.min_face_size_px,
        min_sharpness=policy.min_sharpness, min_brightness=policy.min_brightness, max_brightness=policy.max_brightness)
    return issues


async def check(db, data: Optional[str]) -> CheckedPhoto:
    """The picture as it would be saved, or why it can't be used."""
    if not (data or "").strip():
        raise _error("photo_required", "Add a recent photo of the student.")
    policy = await get_face_policy(db)
    image = await asyncio.to_thread(to_jpeg, data)
    await db.commit()  # gives the connection back while waiting for the engine
    result = (await insightface_service.aprocess_frames([as_frame(image)], with_liveness=False))[0]
    if issues := _problems(result, policy):
        reasons = ", and ".join(_PROBLEMS.get(i, i) for i in issues)
        raise _error("photo_unclear", f"This photo can't be used: {reasons}. Choose another one.", issues=issues)
    return CheckedPhoto(image, result["face"]["embedding"])


async def save(db, student: Student, photo: CheckedPhoto, actor: User) -> Optional[bool]:
    """Save or replace the photo. Returns whether an existing face registration matches it
    (``None`` when no face is registered)."""
    now = app_now()
    row = await db.get(StudentPhoto, student.id)
    if row is None:
        row = StudentPhoto(student_id=student.id)
        db.add(row)
    row.image, row.uploaded_by, row.uploaded_at = photo.image, actor.id, now
    student.photo_at = now  # recorded in the change log
    await db.flush()
    if not student.face_encoding:
        return None
    policy = await get_face_policy(db)
    templates = await face_store.load_templates(db, student, model_id=insightface_service.model_id)
    return face_math.best_similarity(templates, photo.embedding) >= policy.match_threshold


async def image_of(db, student_id: int) -> Optional[bytes]:
    return (await db.execute(select(StudentPhoto.image).where(StudentPhoto.student_id == student_id))).scalar()
