"""``GET /students/list`` and ``/students/summary``: search, filters, order, pages and who sees whom."""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.clock import app_today

LIST, SUMMARY = "/api/students/list", "/api/students/summary"


@pytest.fixture
async def world(db, factory, auth_headers):
    law, arts = await factory.faculty(name="Law"), await factory.faculty(name="Fine Arts")
    make = factory.student
    people = {
        "asha": await make(faculty=law, semester=1, batch=2025, full_name="Asha Rai", student_id="LAW-1",
                           email="asha@example.com"),
        "bina": await make(faculty=law, semester=3, batch=2024, full_name="Bina 100% Lama", student_id="LAW-2",
                           email="bina@example.com"),
        "chet": await make(faculty=arts, semester=3, batch=2024, full_name="Chet Rai", student_id="ART-1",
                           email="chet@example.com"),
    }
    await db.execute(text("UPDATE students SET phone_number = '9800000001' WHERE student_id = 'LAW-2'"))
    await db.execute(text("UPDATE students SET face_enrollment_status = 'enrolled' WHERE student_id = 'LAW-1'"))
    await db.execute(text("UPDATE students SET face_enrollment_status = 'reset' WHERE student_id = 'ART-1'"))
    await factory.term(start_date=app_today() - timedelta(days=30), end_date=app_today() + timedelta(days=60))
    teacher = await factory.teacher(faculty=law)
    subject = await factory.subject(faculty=law)
    await factory.class_schedule(subject=subject, faculty=law, day_of_week="MONDAY", start_time="09:00",
                                 end_time="10:00", semester=3, teacher=teacher)
    admin = await factory.admin()
    await db.commit()

    class W:
        pass

    w = W()
    w.__dict__.update(people, law=law, arts=arts, admin=auth_headers(admin), teacher=auth_headers(teacher),
                      student=auth_headers(people["asha"]))
    return w


async def _names(client, headers, **params) -> list[str]:
    res = await client.get(LIST, params=params, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] >= len(body["items"])
    return [s["name"].split()[0] for s in body["items"]]


@pytest.mark.parametrize("params, expected", [
    ({}, ["Asha", "Bina", "Chet"]),
    ({"search": "rai"}, ["Asha", "Chet"]),
    ({"search": " law-2 "}, ["Bina"]),
    ({"search": "chet@"}, ["Chet"]),
    ({"search": "980000"}, ["Bina"]),
    ({"search": "fine a"}, ["Chet"]),
    ({"search": "2024"}, ["Bina", "Chet"]),
    ({"search": "100%"}, ["Bina"]),  # % is a character, not a wildcard
    ({"search": "%"}, ["Bina"]),
    ({"semester": [1, 3], "batch": 2024}, ["Bina", "Chet"]),
    ({"face": "registered"}, ["Asha"]),
    ({"face": "not_registered"}, ["Bina", "Chet"]),
    ({"face": "reset"}, ["Chet"]),
    ({"sort": "name", "descending": True}, ["Chet", "Bina", "Asha"]),
    ({"sort": "batch"}, ["Bina", "Chet", "Asha"]),
])
async def test_search_filters_and_order(client, world, params, expected):
    assert await _names(client, world.admin, **params) == expected


async def test_faculty_filter_and_pages(client, world):
    assert await _names(client, world.admin, faculty_id=world.law.id) == ["Asha", "Bina"]
    res = (await client.get(LIST, params={"skip": 1, "limit": 1}, headers=world.admin)).json()
    assert res["total"] == 3 and [s["student_id"] for s in res["items"]] == ["LAW-2"]
    assert res["items"][0]["faculty"] == "Law" and res["items"][0]["face_encoding"] is None
    assert (await client.get(LIST, params={"limit": 201}, headers=world.admin)).status_code == 422


async def test_summary(client, world):
    body = (await client.get(SUMMARY, headers=world.admin)).json()
    assert body["total"] == 3 and body["without_face"] == 2 and body["batches"] == [2025, 2024]
    assert {f["faculty_id"]: f["count"] for f in body["by_faculty"]} == {world.law.id: 2, world.arts.id: 1}


async def test_teachers_see_their_classes_and_students_nothing(client, world):
    assert await _names(client, world.teacher) == ["Bina"]
    assert await _names(client, world.teacher, search="rai") == []
    assert (await client.get(SUMMARY, headers=world.teacher)).json()["total"] == 1
    for url in (LIST, SUMMARY):
        assert (await client.get(url, headers=world.student)).status_code == 403
    own = (await client.get("/api/students/", headers=world.student)).json()
    assert [s["student_id"] for s in own] == ["LAW-1"]


async def test_removed_students_are_apart_until_restored(client, world, factory, auth_headers):
    url = f"/api/students/{world.chet.id}"
    chet = auth_headers(world.chet)
    assert (await client.delete(url, headers=world.admin)).status_code == 200
    assert (await client.get("/api/students/", headers=chet)).status_code == 401
    assert await _names(client, world.admin) == ["Asha", "Bina"]
    assert await _names(client, world.admin, search="chet") == []
    assert await _names(client, world.admin, removed=True) == ["Chet"]
    assert await _names(client, world.admin, removed=True, search="asha") == []
    body = (await client.get(SUMMARY, headers=world.admin)).json()
    assert (body["total"], body["without_face"], body["removed"]) == (2, 1, 1)
    assert body["by_faculty"] == [{"faculty_id": world.law.id, "count": 2}]
    counts = (await client.get("/api/analytics/dashboard-summary", headers=world.admin)).json()
    assert counts["system"]["total_students"] == 2

    limited = auth_headers(await factory.admin(permissions=[]))
    for headers in (world.teacher, limited, world.student):
        assert (await client.post(f"{url}/restore", headers=headers)).status_code == 403
    assert (await client.post("/api/students/999999/restore", headers=world.admin)).status_code == 404
    assert (await client.post(f"{url}/restore", headers=world.admin)).json() == {"id": world.chet.id, "is_active": True}
    assert await _names(client, world.admin) == ["Asha", "Bina", "Chet"]
    assert await _names(client, world.admin, removed=True) == []


async def test_removal_signs_out_for_good(client, world, db):
    """Restoring doesn't bring old sign-ins back to life."""
    await db.execute(text("INSERT INTO user_sessions (id, user_id, expires_at) "
                          "VALUES ('s1', :u, now() + interval '1 day')"), {"u": world.chet.user_id})
    await db.commit()
    await client.delete(f"/api/students/{world.chet.id}", headers=world.admin)
    await client.post(f"/api/students/{world.chet.id}/restore", headers=world.admin)
    assert (await db.execute(text("SELECT revoked_at IS NOT NULL FROM user_sessions WHERE id = 's1'"))).scalar_one()


async def test_one_student_has_their_class(client, world):
    body = (await client.get(f"/api/students/{world.bina.id}", headers=world.admin)).json()
    assert (body["faculty_id"], body["semester"], body["batch"], body["graduated_on"]) == (world.law.id, 3, 2024, None)
