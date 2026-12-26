"""``GET /teachers/list``: the pages of the Teachers page."""
from __future__ import annotations

import pytest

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
