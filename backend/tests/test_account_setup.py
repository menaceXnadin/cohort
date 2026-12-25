"""Teachers, administrators and students who are added one by one choose their own password through a link."""
from __future__ import annotations

import pytest

from app.services import email_outbox
from tests.test_email import _queue, _text, mail  # noqa: F401
from tests.support.fake_face import frontal
from tests.test_student_photos import ME, new_student

PASSWORD = "my-own-password"
WHO = {"email": "new.person@example.com", "full_name": "New Person"}
ROLES = ("admins", "teachers", "students")


@pytest.fixture
async def add(client, db, factory, auth_headers, fake_face):
    faculty, office = await factory.faculty(), auth_headers(await factory.admin())
    await db.commit()
    fake_face.set_frames([frontal(ME)])

    async def _add(kind, **user):
        body = {"admins": {"name": "New Person"}, "teachers": {"name": "New Person", "faculty_id": faculty.id},
                "students": new_student(faculty)}[kind]
        return await client.post(f"/api/{kind}/", headers=office, json={**body, "user": {**WHO, **user}})

    _add.office = office
    return _add


async def _choose(client, url, password=PASSWORD):
    return await client.post("/api/auth/reset-password", json={"token": url.split("token=")[1], "new_password": password})


async def _sign_in(client, password=PASSWORD):
    return await client.post("/api/auth/login", json={"email": WHO["email"], "password": password})


@pytest.mark.parametrize("kind", ROLES)
async def test_new_people_choose_their_own_password(add, client, db, kind):
    res = await add(kind)
    assert res.status_code in (200, 201), res.text
    made = res.json()
    assert made["setup_url"] and made["link_expires_at"]
    assert (await _choose(client, made["setup_url"])).status_code == 200
    signed_in = await _sign_in(client)
    assert signed_in.status_code == 200 and signed_in.json()["user"]["full_name"] == "New Person"
    assert (await _choose(client, made["setup_url"], "another-password")).status_code == 400  # works once
    assert await _queue(db) == []  # email is off
    assert not (await client.get(f"/api/{kind}/{made['id']}", headers=add.office)).json().get("setup_url")


@pytest.mark.parametrize("kind", ROLES)
async def test_a_password_that_is_sent_still_works(add, client, kind):
    made = (await add(kind, password=PASSWORD)).json()
    assert (made["setup_url"], made["link_expires_at"]) == (None, None)
    assert (await _sign_in(client)).status_code == 200


@pytest.mark.parametrize("kind", ROLES)
async def test_a_short_password_is_refused(add, kind):
    assert (await add(kind, password="short")).status_code == 422


@pytest.mark.parametrize("kind, says", [
    ("admins", "the work of the office"), ("teachers", "the registers of your classes"), ("students", "your classes, attendance")])
async def test_the_link_is_also_emailed(add, client, db, mail, kind, says):  # noqa: F811
    assert (await add(kind)).status_code in (200, 201)
    assert await email_outbox.send_due(db) == 1
    [message] = mail.sent
    assert WHO["email"] in message["To"] and says in _text(message)
    assert (await _choose(client, _text(message).split("Choose your password:\n")[1].split()[0])).status_code == 200
    assert (await _sign_in(client)).status_code == 200


async def test_the_older_student_endpoint_still_needs_a_password(client, db, factory, auth_headers):
    faculty, admin = await factory.faculty(), await factory.admin()
    body = {**new_student(faculty), "user": WHO}
    assert (await client.post("/api/auth/register-student", headers=auth_headers(admin), json=body)).status_code == 422
