"""``GET /teachers/list``: the pages of the Teachers page."""
from __future__ import annotations

import pytest
from sqlalchemy import text

pytestmark = pytest.mark.integration


async def test_pages_search_and_faculty(client, db, factory, auth_headers):
    cs, law = await factory.faculty(name="Computer Science"), await factory.faculty(name="Law")
    await factory.teacher(full_name="Chandra KC", faculty=law, teacher_id="T-3", department="Civil")
    await factory.teacher(full_name="Asha Rai", faculty=cs, teacher_id="T-1", email="asha@example.com")
    await factory.teacher(full_name="Bimal Lama", faculty=cs, teacher_id="T_2", department="Networks")
    admin = auth_headers(await factory.admin())
    await db.commit()

    async def names(**params):
        body = (await client.get("/api/teachers/list", headers=admin, params=params)).json()
        return body["total"], [t["name"] for t in body["items"]]

    assert await names() == (3, ["Asha Rai", "Bimal Lama", "Chandra KC"])
    assert await names(limit=2) == (3, ["Asha Rai", "Bimal Lama"])
    assert await names(limit=2, skip=2) == (3, ["Chandra KC"])
    assert await names(faculty_id=cs.id) == (2, ["Asha Rai", "Bimal Lama"])
    for term, name in (("  bimal ", "Bimal Lama"), ("t-3", "Chandra KC"), ("asha@", "Asha Rai"), ("network", "Bimal Lama"),
                       ("_", "Bimal Lama")):
        assert await names(search=term) == (1, [name])
    assert await names(search="civil", faculty_id=cs.id) == (0, [])


async def test_only_admins(client, db, factory, auth_headers):
    teacher, student = await factory.teacher(), await factory.student()
    await db.commit()
    for person in (teacher, student):
        assert (await client.get("/api/teachers/list", headers=auth_headers(person))).status_code == 403


async def test_removed_teachers_are_apart_until_restored(client, db, factory, auth_headers):
    world = await factory.cohort(n_students=0)
    other = await factory.teacher(full_name="Other")
    admin, limited = auth_headers(await factory.admin()), auth_headers(await factory.admin(permissions=[]))
    await db.commit()
    url, me = f"/api/teachers/{world.teacher.id}", auth_headers(world.teacher)

    async def ids(**params):
        return [t["id"] for t in (await client.get("/api/teachers/list", headers=admin, params=params)).json()["items"]]

    async def classes():
        return (await db.execute(text("SELECT count(*) FROM class_schedules WHERE teacher_id = :t"), {"t": world.teacher.id})).scalar()

    before = await classes()
    assert (await client.delete(url, headers=limited)).status_code == 403
    assert (await client.delete(url, headers=admin)).status_code == 204
    assert (await client.get("/api/teachers/me", headers=me)).status_code == 401
    assert (await ids(), await ids(removed=True)) == ([other.id], [world.teacher.id])
    counts = (await client.get("/api/teachers/stats/count", headers=admin)).json()
    assert (counts["total_teachers"], counts["removed"]) == (1, 1)
    assert before > 0 and await classes() == before

    slot = (await db.execute(text("SELECT id FROM class_schedules LIMIT 1"))).scalar()
    assert (await client.post(f"{url}/assignments", headers=admin, json={"schedule_id": slot})).status_code == 409

    assert (await client.post(f"{url}/restore", headers=limited)).status_code == 403
    assert (await client.post("/api/teachers/999999/restore", headers=admin)).status_code == 404
    assert (await client.post(f"{url}/restore", headers=admin)).json() == {"id": world.teacher.id, "is_active": True}
    assert (await client.get("/api/teachers/me", headers=me)).status_code == 200
    assert await ids(removed=True) == []


async def test_deleting_for_good_needs_an_unused_teacher(client, db, factory, auth_headers):
    used, unused = await factory.teacher(), await factory.teacher()
    admin = await factory.admin()
    await factory.attendance_record(student=await factory.student(), subject=await factory.subject(), date="2026-01-05", marked_by=used)
    await db.commit()
    headers = auth_headers(admin)
    assert (await client.delete(f"/api/teachers/{used.id}?hard=true", headers=headers)).status_code == 409
    assert (await client.delete(f"/api/teachers/{unused.id}?hard=true", headers=headers)).status_code == 204
    left = (await db.execute(text("SELECT id FROM teachers"))).scalars().all()
    assert left == [used.id]
    assert (await db.execute(text("SELECT count(*) FROM users WHERE id = :u"), {"u": unused.user_id})).scalar() == 0
