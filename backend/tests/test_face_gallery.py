"""One-to-many face search (face-verification.md §8a): the copy in memory must follow the database."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.clock import app_now
from app.services import face_gallery
from tests.support.fake_face import MODEL_ID, blend, unit_embedding

pytestmark = pytest.mark.integration


async def register(db, student, embedding, *, minutes_ago=0):
    await db.execute(text("UPDATE students SET face_encoding = CAST(:e AS json), face_registered_at = :at, face_model = :m WHERE id = :id"),
                     {"e": json.dumps(embedding) if embedding else None, "at": app_now() - timedelta(minutes=minutes_ago),
                      "m": MODEL_ID, "id": student.id})


async def who(db, embedding, **kw):
    found = await face_gallery.closest_student(db, embedding, model_id=MODEL_ID, **kw)
    return found and (found[0], round(found[1], 3))


async def test_search_follows_registrations_changes_and_deletions(db, factory):
    a, b, c = [await factory.student() for _ in range(3)]
    face_a, face_b, face_c = (unit_embedding(n) for n in (10, 20, 30))
    assert await who(db, face_a) is None
    await register(db, a, face_a, minutes_ago=600)
    await register(db, b, face_b, minutes_ago=500)
    assert await who(db, face_a) == (a.id, 1.0)
    assert (await who(db, face_a, exclude_student_id=a.id))[0] == b.id

    await register(db, c, face_c)  # a new one is found, also when it was committed a little late
    assert await who(db, face_c) == (c.id, 1.0)
    await register(db, b, face_a, minutes_ago=5)  # registered again with another face
    assert await who(db, face_a, exclude_student_id=a.id) == (b.id, 1.0)
    await register(db, a, None)  # deleted: never found again, although it is still in memory
    assert await who(db, face_a, exclude_student_id=b.id) != (a.id, 1.0)

    await db.execute(text("UPDATE users SET is_active = false WHERE id = :id"), {"id": c.user_id})
    assert await who(db, face_c) == (c.id, 1.0)
    assert (await who(db, face_c, active_only=True))[0] == b.id


async def test_templates_count_too(db, factory):
    a, b = await factory.student(), await factory.student()
    front, turned = unit_embedding(10), unit_embedding(20)
    await register(db, a, blend(front, turned, 0.5))
    await register(db, b, unit_embedding(30))
    for model, face in ((MODEL_ID, turned), ("another/model", front)):
        await db.execute(text("INSERT INTO face_templates (student_id, model, pose, embedding) VALUES (:s, :m, 'left', CAST(:e AS jsonb))"),
                         {"s": a.id, "m": model, "e": json.dumps(face)})
    assert await who(db, turned) == (a.id, 1.0)
    assert (await who(db, front))[1] < 0.9


async def test_many_registrations_are_read_in_parts(db, factory, monkeypatch):
    monkeypatch.setattr(face_gallery, "CHUNK", 2)
    monkeypatch.setattr(face_gallery, "SHORTLIST", 1)
    students = [await factory.student() for _ in range(5)]
    for n, student in enumerate(students):
        await register(db, student, unit_embedding(10 + n))
    for n, student in enumerate(students):
        assert await who(db, unit_embedding(10 + n)) == (student.id, 1.0)


async def test_no_database_connection_is_held_while_the_engine_works(client, db, factory, auth_headers, fake_face, face_policy, monkeypatch):
    """A class waiting for the face engine must not take the connections every other page needs."""
    held = []
    engine = fake_face.aprocess_frames

    async def watched(frames, **kw):
        held.append(db.in_transaction())
        return await engine(frames, **kw)

    monkeypatch.setattr(fake_face, "aprocess_frames", watched)
    await face_policy(require_liveness=False)
    student = await factory.student(face_encoding=json.dumps(unit_embedding(10)))
    new = await factory.student()
    await factory.student_photo(new)
    await db.commit()
    for who_, path, body in (
        (student, "verify-face", {"image_data": "x"}),
        (student, "verify-identity", {"image_data": "x"}),
        (new, "register-face-multi", {"images": ["x"] * 3, "consent": True}),
    ):
        headers = auth_headers(who_)
        if path == "register-face-multi":
            challenge = await client.post("/api/face-recognition/challenge", headers=headers, json={"purpose": "enrolment"})
            body["challenge_id"] = challenge.json()["challenge_id"]
        await client.post(f"/api/face-recognition/{path}", headers=headers, json=body)
    assert held == [False, False, False]
