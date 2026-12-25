"""The university's name and logo, photos of staff, and ID cards (DOMAIN_RULES §19)."""
from __future__ import annotations

import base64
import io
from datetime import date, datetime

import pytest
from PIL import Image

from app.models import Staff, StaffContract, StudentPhoto

pytestmark = pytest.mark.integration

NOW = datetime(2025, 9, 25, 9, 0)


def picture(size=(600, 800), fmt="JPEG", mode="RGB") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (120, 90, 80) if mode == "RGB" else (120, 90, 80, 0)).save(out, fmt)
    return out.getvalue()


def opened(data_url: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])))


def code(res):
    return res.status_code, res.json()["detail"]["code"]


async def test_the_university_and_its_logo(client, factory, auth_headers):
    admin = auth_headers(await factory.admin(permissions=["manage_settings"]))
    other = auth_headers(await factory.admin(permissions=["manage_students"]))
    await factory.session.commit()
    empty = (await client.get("/api/university")).json()  # nobody signed in
    assert empty == {"name": "", "address": "", "phone": "", "email": "", "website": "", "card_signer": "", "logo_at": None}
    assert code(await client.get("/api/university/logo")) == (404, "logo_not_found")

    body = {"name": "  Himal University ", "address": "Kathmandu", "card_signer": "Registrar"}
    assert code(await client.put("/api/university", headers=other, json=body)) == (403, "permission_required")
    assert (await client.put("/api/university", headers=admin, json={"name": "x" * 121})).status_code == 422

    async def send(data: bytes, headers=admin):
        return await client.put("/api/university/logo", headers=headers, files={"file": ("logo.png", data)})

    assert code(await send(picture(), other)) == (403, "permission_required")
    assert code(await send(b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>")) == (422, "logo_unreadable")
    assert code(await send(picture((5001, 5000), "PNG"))) == (422, "logo_too_large")
    assert code(await send(b"x" * (2 * 1024 * 1024 + 1))) == (413, "file_too_large")
    first = (await send(picture((1024, 256), "PNG", "RGBA"))).json()["logo_at"]
    assert first
    # The words don't touch the logo
    saved = (await client.put("/api/university", headers=admin, json=body)).json()
    assert (saved["name"], saved["phone"], saved["logo_at"]) == ("Himal University", "", first)
    res = await client.get("/api/university/logo")
    logo = Image.open(io.BytesIO(res.content))
    assert (res.headers["content-type"], logo.format, logo.size, logo.mode) == ("image/png", "PNG", (512, 128), "RGBA")

    assert (await client.delete("/api/university/logo", headers=admin)).json() == {**saved, "logo_at": None}
    assert code(await client.get("/api/university/logo")) == (404, "logo_not_found")


async def test_cards_of_a_class(client, db, factory, frozen_now, auth_headers):
    frozen_now(NOW)
    law, arts = await factory.faculty(name="Law"), await factory.faculty()
    admin = await factory.admin(permissions=["manage_students"])
    hr = auth_headers(await factory.admin(permissions=["manage_hr"]))

    async def student(number, photo=True, **over):
        s = await factory.student(**{"faculty": law, "semester": 1, "student_id": number, "full_name": number,
                                     "photo_at": NOW.astimezone() if photo else None, **over})
        if photo:
            db.add(StudentPhoto(student_id=s.id, image=picture()))
            await db.flush()
        return s

    asha, bina = await student("L-1"), await student("L-2")
    await student("L-3", photo=False)
    await student("L-4", semester=2)
    await student("A-1", faculty=arts)
    await student("L-5", graduated_on=date(2025, 7, 1))
    gone = await student("L-6", is_active=False)
    await db.commit()
    headers = auth_headers(admin)

    async def cards(headers=headers, **params):
        return await client.get("/api/id-cards/students", headers=headers, params=params)

    page = (await cards(faculty_id=law.id, semester=1)).json()
    assert [c["number"] for c in page["cards"]] == ["L-1", "L-2"]
    assert (page["total"], page["issued_on"], page["suggested_until"]) == (2, "2025-09-25", "2026-09-25")
    assert page["without_photo"] == {"total": 1, "people": [{"number": "L-3", "name": "L-3"}]}
    card = page["cards"][0]
    assert (card["id"], card["title"], card["ends_on"]) == (asha.id, "Law", None)
    assert opened(card["photo"]).size == (300, 360)
    rest = (await cards(faculty_id=law.id, semester=1, skip=1, limit=1)).json()
    assert (rest["total"], [c["id"] for c in rest["cards"]]) == (2, [bina.id])
    assert [c["id"] for c in (await cards(student_id=bina.id)).json()["cards"]] == [bina.id]
    assert (await cards(student_id=gone.id)).json()["cards"] == []
    assert code(await cards(faculty_id=law.id)) == (422, "class_or_student")
    for who in (hr, auth_headers(asha), auth_headers(await factory.teacher())):
        assert (await cards(who, faculty_id=law.id, semester=1)).status_code == 403


async def test_photos_and_cards_of_staff(client, db, factory, frozen_now, auth_headers):
    frozen_now(NOW)
    admin = auth_headers(await factory.admin(permissions=["manage_hr"]))
    people = {}
    for name, periods in {"Gita": [("2025-01-01", None)], "Hari": [("2025-01-01", "2025-12-31"), ("2026-01-01", "2026-03-31")],
                          "Left": [("2024-01-01", "2024-12-31")], "Nobody": [], "Rita": [("2025-01-01", None)]}.items():
        staff = Staff(number=name[0], full_name=name)
        db.add(staff)
        await db.flush()
        for start, end in periods:
            db.add(StaffContract(staff_id=staff.id, kind="permanent", job_title="Guard", department="Gate", basic_salary=1, pay_items=[],
                                 starts_on=date.fromisoformat(start), ends_on=end and date.fromisoformat(end)))
        people[name] = staff.id
    await db.commit()
    photo = base64.b64encode(picture()).decode()

    url = f"/api/hr/staff/{people['Gita']}/photo"
    assert code(await client.get(url, headers=admin)) == (404, "photo_not_found")
    assert code(await client.put(url, headers=admin, json={"photo": "bm90IGEgcGljdHVyZQ=="})) == (422, "photo_unreadable")
    stranger = auth_headers(await factory.admin(permissions=["manage_students"]))
    for method in ("GET", "PUT"):
        assert code(await client.request(method, url, headers=stranger, json={"photo": photo})) == (403, "permission_required")
    for name in ("Gita", "Hari", "Left", "Nobody", "Gita"):  # the second one replaces the first
        res = await client.put(f"/api/hr/staff/{people[name]}/photo", headers=admin, json={"photo": photo})
        assert res.status_code == 200, res.text
    assert Image.open(io.BytesIO((await client.get(url, headers=admin)).content)).format == "JPEG"
    assert (await client.get(f"/api/hr/staff/{people['Gita']}", headers=admin)).json()["photo_at"]

    page = (await client.get("/api/id-cards/staff", headers=admin)).json()
    assert [(c["name"], c["title"], c["detail"], c["ends_on"]) for c in page["cards"]] == [
        ("Gita", "Guard", "Gate", None), ("Hari", "Guard", "Gate", "2026-03-31")]  # until the last contract ends
    assert page["without_photo"] == {"total": 1, "people": [{"number": "R", "name": "Rita"}]}
    one = (await client.get("/api/id-cards/staff", headers=admin, params={"staff_id": people["Hari"]})).json()
    assert [c["name"] for c in one["cards"]] == ["Hari"]
    assert (await client.get("/api/id-cards/staff", headers=stranger)).status_code == 403
    # A record made by mistake can still be deleted
    assert (await client.delete(f"/api/hr/staff/{people['Nobody']}", headers=admin)).status_code == 200
