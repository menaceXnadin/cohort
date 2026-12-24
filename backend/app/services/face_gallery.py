"""Whose face is this? One-to-many search over every registered student (face-verification.md §8a).

Reading every signature from the database takes a minute at 50,000 students, so the composites (one
per student, 2 KB each) stay in memory as a matrix. A search takes the closest ``SHORTLIST``
students from it and then compares with their composites *and* templates as they are in the
database now. So a stale copy can't bring back a deleted face.

Before each search the copy takes over registrations made since the last one, also by other
server processes.
"""
from __future__ import annotations

import asyncio
import json
import weakref
from datetime import datetime, timedelta
from typing import Any, Optional, Sequence

import numpy as np
from sqlalchemy import Text, cast, or_, select

from app.models import FaceTemplate, Student, User

SHORTLIST = 200
CHUNK = 1000
#: ``face_registered_at`` is set before the row is committed; look back this far for late commits
OVERLAP = timedelta(minutes=30)


def _unit_rows(encodings: Sequence[Any], size: int) -> tuple[np.ndarray, np.ndarray]:
    """``(rows of length 1, which inputs were usable)``. Accepts JSON text or lists."""
    out = np.zeros((len(encodings), size), dtype=np.float32)
    ok = np.zeros(len(encodings), dtype=bool)
    for i, encoding in enumerate(encodings):
        vector = np.asarray(json.loads(encoding) if isinstance(encoding, str) else encoding, dtype=np.float32)
        norm = float(np.linalg.norm(vector)) if vector.shape == (size,) else 0.0
        if norm > 0:
            out[i], ok[i] = vector / norm, True
    return out, ok


class _Composites:
    def __init__(self) -> None:
        self.clear()

    def clear(self) -> None:
        self.ids = np.empty(0, dtype=np.int64)
        self.matrix = np.empty((0, 0), dtype=np.float32)
        self.used = 0
        self.position: dict[int, int] = {}
        self.versions: dict[int, Optional[datetime]] = {}
        self.newest: Optional[datetime] = None
        self._lock: Optional[asyncio.Lock] = None
        self._loop: Optional[weakref.ReferenceType] = None

    def lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is None or self._loop() is not loop:
            self._lock, self._loop = asyncio.Lock(), weakref.ref(loop)
        return self._lock

    def _put(self, ids: Sequence[int], rows: np.ndarray) -> None:
        new = [i for i in ids if i not in self.position]
        if self.used + len(new) > len(self.ids):
            room = max(self.used + len(new), int(len(self.ids) * 1.25), CHUNK)
            matrix = np.zeros((room, rows.shape[1]), dtype=np.float32)
            all_ids = np.zeros(room, dtype=np.int64)
            if self.used:
                matrix[:self.used] = self.matrix[:self.used]
                all_ids[:self.used] = self.ids[:self.used]
            self.matrix, self.ids = matrix, all_ids
        for student_id in new:
            self.position[student_id] = self.used
            self.ids[self.used] = student_id
            self.used += 1
        self.matrix[[self.position[i] for i in ids]] = rows

    async def refresh(self, db, size: int) -> None:
        if self.matrix.shape[1] not in (0, size):
            self.clear()
        q = select(Student.id, Student.face_registered_at).where(Student.face_encoding.isnot(None))
        if self.newest is not None:
            q = q.where(or_(Student.face_registered_at > self.newest - OVERLAP, Student.face_registered_at.is_(None)))
        changed = [(sid, at) for sid, at in (await db.execute(q)).all()
                   if sid not in self.versions or self.versions[sid] != at]
        for i in range(0, len(changed), CHUNK):
            versions = dict(changed[i:i + CHUNK])
            # As text: the JSON is parsed in a thread, not on the event loop
            rows = (await db.execute(select(Student.id, cast(Student.face_encoding, Text)).where(
                Student.id.in_(versions), Student.face_encoding.isnot(None)))).all()
            matrix, ok = await asyncio.to_thread(_unit_rows, [encoding for _, encoding in rows], size)
            self._put([sid for (sid, _), good in zip(rows, ok) if good], matrix[ok])
            self.versions.update({sid: versions[sid] for sid, _ in rows})
        times = [at for _, at in changed if at is not None]
        self.newest = max([*times, *([self.newest] if self.newest else [])], default=None)

    def closest(self, probe: np.ndarray, exclude: Optional[int]) -> list[int]:
        if not self.used:
            return []
        similarity = self.matrix[:self.used] @ probe
        count = min(SHORTLIST + 1, self.used)
        best = np.argpartition(-similarity, count - 1)[:count]
        return [int(self.ids[i]) for i in best if int(self.ids[i]) != exclude]


_composites = _Composites()


def clear() -> None:
    """Forget the copy in memory (tests; the next search reads it again)."""
    _composites.clear()


async def closest_student(db, embedding: Sequence[float], *, model_id: str, exclude_student_id: Optional[int] = None,
                          active_only: bool = False) -> Optional[tuple[int, float]]:
    """``(student_id, similarity)`` of the most similar registered student, or ``None`` without any."""
    probe_rows, ok = _unit_rows([embedding], len(embedding))
    if not ok[0]:
        return None
    probe = probe_rows[0]
    async with _composites.lock():
        await _composites.refresh(db, len(probe))
        shortlist = await asyncio.to_thread(_composites.closest, probe, exclude_student_id)
    if not shortlist:
        return None
    q = select(Student.id, cast(Student.face_encoding, Text)).where(Student.id.in_(shortlist), Student.face_encoding.isnot(None))
    if active_only:
        q = q.join(User, Student.user_id == User.id).where(User.is_active.is_(True))
    current = [(sid, encoding) for sid, encoding in (await db.execute(q)).all()]
    allowed = {sid for sid, _ in current}
    templates = (await db.execute(select(FaceTemplate.student_id, cast(FaceTemplate.embedding, Text)).where(
        FaceTemplate.student_id.in_(allowed), FaceTemplate.model == model_id))).all()
    entries = [*current, *((sid, embedding) for sid, embedding in templates)]
    if not entries:
        return None
    rows, ok = await asyncio.to_thread(_unit_rows, [encoding for _, encoding in entries], len(probe))
    if not ok.any():
        return None
    similarity = np.where(ok, rows @ probe, -np.inf)
    best = int(np.argmax(similarity))
    return entries[best][0], float(similarity[best])
