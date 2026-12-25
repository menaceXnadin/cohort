"""Hostels (DOMAIN_RULES §17): rooms, places, moving, monthly fees, who may see it."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select, text

from app.models import AuditLog, EnhancedNotification

pytestmark = pytest.mark.integration

NOW = datetime(2025, 10, 10, 9, 0)


@pytest.fixture
async def house(client, db, factory, frozen_now, auth_headers):
    """Block A has room 1 (2 beds, Rs. 5,000) and room 2 (1 bed, Rs. 8,000); Block B has room 1 (free of charge)."""
    class H:
        pass

    h = H()
    h.clock = frozen_now(NOW)
    h.ana, h.bo, h.cy = [await factory.student(full_name=n, enrolled_on=date(2025, 1, 1)) for n in ("Ana", "Bo", "Cy")]
    h.admin = auth_headers(await factory.admin(permissions=["manage_hostel"]))
    h.fees = auth_headers(await factory.admin(permissions=["manage_fees"]))
    h.a = auth_headers(h.ana)
    await db.commit()

    async def send(method, path, /, body=None, headers=None, url="/api/hostels", **params):
        return await client.request(method, f"{url}{path}", headers=headers or h.admin, json=body, params=params)

    async def ok(method, path, /, body=None, **kw):
        res = await send(method, path, body, **kw)
        assert res.status_code == 200, res.text
        return res.json()

    h.one = (await ok("POST", "", {"name": "Block A", "residents": "women", "warden_name": "Mina", "warden_phone": "980"}))["id"]
    h.two = (await ok("POST", "", {"name": "Block B"}))["id"]
    await ok("POST", f"/{h.one}/rooms", {"numbers": ["1"], "beds": 2, "monthly_fee": 5000})
    await ok("POST", f"/{h.one}/rooms", {"numbers": ["2"], "beds": 1, "monthly_fee": 8000})
    await ok("POST", f"/{h.two}/rooms", {"numbers": ["1"], "beds": 4})
    h.r1, h.r2 = [r["id"] for r in (await ok("GET", f"/{h.one}"))["room_list"]]
    h.free, = [r["id"] for r in (await ok("GET", f"/{h.two}"))["room_list"]]

    async def place(student, room, on="2025-10-01"):
        return await send("POST", "/stays", {"student_id": student.id, "room_id": room, "moved_in": on})

    async def placed(student, room, on="2025-10-01"):
        res = await place(student, room, on)
        assert res.status_code == 200, res.text
        return res.json()["id"]

    async def charge(month="2025-10-01", hostel=None, due_on="2025-10-20"):
        return await send("POST", "/bills", {"hostel_id": hostel or h.one, "month": month, "due_on": due_on})

    async def balance(student):
        return (await ok("GET", f"/students/{student.id}", headers=h.fees, url="/api/fees"))["balance"]

    h.send, h.ok, h.place, h.placed, h.charge, h.balance = send, ok, place, placed, charge, balance
    return h


def code(res):
    return res.status_code, res.json()["detail"]["code"]


async def test_hostels_and_rooms(house):
    listed = (await house.ok("GET", ""))["hostels"]
    assert [(x["name"], x["rooms"], x["beds"], x["taken"]) for x in listed] == [("Block A", 2, 3, 0), ("Block B", 1, 4, 0)]
    assert code(await house.send("POST", "", {"name": "block a"})) == (409, "hostel_exists")
    assert await house.ok("POST", f"/{house.two}/rooms", {"numbers": ["10", "9", "A-2"], "beds": 2}) == {"added": 3}
    assert [r["number"] for r in (await house.ok("GET", f"/{house.two}"))["room_list"]] == ["1", "9", "10", "A-2"]
    assert code(await house.send("POST", f"/{house.two}/rooms", {"numbers": ["11", "a-2"], "beds": 2})) == (409, "room_exists")
    assert code(await house.send("POST", f"/{house.two}/rooms", {"numbers": ["b1", "B1"], "beds": 2})) == (422, "number_twice")
    assert code(await house.send("DELETE", f"/{house.one}")) == (409, "hostel_has_rooms")

    await house.placed(house.ana, house.r1)
    await house.placed(house.bo, house.r1)
    room = {"number": "1", "beds": 2, "monthly_fee": 5000}
    assert code(await house.send("PUT", f"/rooms/{house.r1}", {**room, "beds": 1})) == (409, "beds_taken")
    assert code(await house.send("PUT", f"/rooms/{house.r1}", {**room, "in_use": False})) == (409, "room_has_residents")
    assert code(await house.send("PUT", f"/rooms/{house.r1}", {**room, "number": "2"})) == (409, "room_exists")
    assert code(await house.send("DELETE", f"/rooms/{house.r1}")) == (409, "room_was_used")
    await house.ok("PUT", f"/rooms/{house.r2}", {"number": "2", "beds": 1, "in_use": False})
    assert code(await house.place(house.cy, house.r2)) == (409, "room_not_in_use")
    assert (await house.ok("GET", ""))["hostels"][0]["beds"] == 2
    await house.ok("DELETE", f"/rooms/{house.r2}")


async def test_a_place_from_moving_in_to_moving_out(db, house):
    stay = await house.placed(house.ana, house.r2)
    assert code(await house.place(house.ana, house.r1)) == (409, "has_a_place")
    assert code(await house.place(house.bo, house.r2)) == (409, "room_full")
    mine = await house.ok("GET", "/me", headers=house.a)
    assert (mine["place"]["hostel_name"], mine["place"]["room_number"], mine["place"]["warden_name"]) == ("Block A", "2", "Mina")
    found, = (await house.ok("GET", "/students", search="ana"))["students"]
    assert found["place"] == "Block A, room 2"

    move = f"/stays/{stay}/move"
    assert code(await house.send("POST", move, {"room_id": house.r2, "on": "2025-10-05"})) == (409, "same_room")
    assert code(await house.send("POST", move, {"room_id": house.free, "on": "2025-10-11"})) == (422, "in_future")
    assert code(await house.send("POST", move, {"room_id": house.free, "on": "2025-09-30"})) == (422, "before_moving_in")
    await house.ok("POST", move, {"room_id": house.free, "on": "2025-10-05"})
    assert code(await house.send("POST", move, {"room_id": house.r1, "on": "2025-10-06"})) == (409, "already_ended")
    now, = (await house.ok("GET", "/stays"))["stays"]
    assert (now["hostel_name"], now["moved_in"], now["student"]["name"]) == ("Block B", "2025-10-05", "Ana")
    assert (await house.ok("GET", "/stays", hostel_id=house.one))["total"] == 0
    await house.placed(house.bo, house.r2)  # the bed is free again

    await house.ok("POST", f"/stays/{now['id']}/end", {"on": "2025-10-09"})
    past = (await house.ok("GET", "/stays", status="past"))["stays"]
    assert [(p["hostel_name"], p["moved_out"]) for p in past] == [("Block B", "2025-10-09"), ("Block A", "2025-10-05")]
    assert code(await house.place(house.ana, house.r1, "2025-10-08")) == (422, "overlaps")
    await house.placed(house.ana, house.r1, "2025-10-09")
    mine = await house.ok("GET", "/me", headers=house.a)
    assert mine["place"]["room_number"] == "1" and len(mine["history"]) == 2

    told = (await db.execute(select(EnhancedNotification.title).where(
        EnhancedNotification.target_user_id == house.ana.user_id).order_by(EnhancedNotification.id))).scalars().all()
    assert told == ["Your place in the hostel", "New hostel room", "Hostel place ended", "Your place in the hostel"]
    log = (await db.execute(select(AuditLog.summary).where(AuditLog.entity_type == "hostel_stay").order_by(AuditLog.id))).scalars().all()
    assert log[0] == f"Added hostel place of Ana ({house.ana.student_id}), Block A room 2"


async def test_places_ahead_and_corrections(db, house):
    ahead = await house.placed(house.ana, house.r2, "2025-11-01")
    assert code(await house.place(house.bo, house.r2)) == (409, "room_full")  # the bed is kept
    await house.ok("POST", f"/stays/{ahead}/move", {"room_id": house.r1, "on": "2025-10-10"})
    stay, = (await house.ok("GET", "/stays"))["stays"]
    assert (stay["id"], stay["room_number"], stay["moved_in"], stay["has_begun"]) == (ahead, "1", "2025-11-01", False)
    await house.ok("POST", f"/stays/{ahead}/end", {"on": "2025-10-10"})
    assert (await house.ok("GET", "/stays"))["total"] == (await house.ok("GET", "/stays", status="past"))["total"] == 0

    wrong = await house.placed(house.bo, house.r2, "2025-10-10")
    await house.ok("POST", f"/stays/{wrong}/move", {"room_id": house.r1, "on": "2025-10-10"})
    assert (await house.ok("GET", "/stays", status="past"))["total"] == 0  # the same day corrects the room
    assert code(await house.place(house.cy, house.r1, "2027-10-10")) == (422, "invalid_date")
    await db.execute(text("UPDATE students SET graduated_on = '2025-10-01' WHERE id IN (:a, :b)"), {"a": house.cy.id, "b": house.bo.id})
    await db.commit()
    assert code(await house.place(house.cy, house.r1)) == (409, "student_left")
    stay, = (await house.ok("GET", "/stays"))["stays"]
    assert stay["student"]["is_studying"] is False  # the office sees who still has a bed


async def test_monthly_fees(db, house):
    await house.placed(house.ana, house.r1, "2025-09-15")
    bo = await house.placed(house.bo, house.r1)
    await house.placed(house.cy, house.free)
    assert await house.ok("GET", "/bills/preview", hostel_id=house.one, month="2025-10-01") == {"students": 2, "amount": 10000, "due_on": None}
    assert (await house.charge()).json() == {"charged": 2}
    assert code(await house.charge()) == (409, "nobody_to_charge")
    assert code(await house.charge(hostel=house.two)) == (409, "nobody_to_charge")  # its room has no fee
    assert [await house.balance(s) for s in (house.ana, house.bo, house.cy)] == [5000, 5000, 0]

    # Bo changes to the dearer room: this month is already charged, the next one costs more
    await house.ok("POST", f"/stays/{bo}/move", {"room_id": house.r2, "on": "2025-10-10"})
    assert code(await house.charge()) == (409, "nobody_to_charge")
    assert (await house.charge("2025-11-01", due_on="2025-11-10")).json() == {"charged": 2}
    assert await house.balance(house.bo) == 13000
    # September: only Ana lived here
    assert (await house.charge("2025-09-01")).json() == {"charged": 1}
    assert code(await house.charge("2025-12-01")) == (422, "invalid_month")
    assert code(await house.charge("2025-10-02")) == (422, "invalid_month")
    assert code(await house.charge("2025-08-01", due_on="2026-08-01")) == (422, "invalid_due_date")

    bills = (await house.ok("GET", "/bills"))["bills"]
    assert [(b["month"], b["students"], b["amount"]) for b in bills] == [("2025-11-01", 2, 13000), ("2025-10-01", 2, 10000), ("2025-09-01", 1, 5000)]
    # The fees office lets Ana off October: she isn't charged again
    account = await house.ok("GET", f"/students/{house.ana.id}", headers=house.fees, url="/api/fees")
    october = next(c for c in account["charges"] if "October" in c["description"])
    assert october["description"] == "Hostel fee October 2025, Block A"
    await house.ok("POST", f"/charges/{october['id']}/cancel", {"reason": "Was away"}, headers=house.fees, url="/api/fees")
    assert code(await house.charge()) == (409, "nobody_to_charge")
    assert (await house.ok("GET", "/bills"))["bills"][1]["amount"] == 5000

    assert await house.ok("POST", f"/bills/{bills[1]['id']}/undo", {"reason": "Wrong fee"}) == {"cancelled": 1}
    assert await house.balance(house.bo) == 8000
    assert (await house.charge()).json() == {"charged": 2}  # Bo now lives in room 2
    assert await house.balance(house.bo) == 16000
    log = (await db.execute(select(AuditLog.summary).where(AuditLog.entity_type == "hostel_bill").order_by(AuditLog.id))).scalars().all()
    assert log[0] == "Added hostel fees of Block A, October 2025" and "Deleted hostel fees of Block A, October 2025" in log


async def test_who_changes_hostels_pays_once(house):
    stay = await house.placed(house.ana, house.r1)
    await house.ok("PUT", f"/rooms/{house.free}", {"number": "1", "beds": 4, "monthly_fee": 3000})
    await house.ok("POST", f"/stays/{stay}/move", {"room_id": house.free, "on": "2025-10-08"})
    leaver = await house.placed(house.bo, house.r1, "2025-09-10")
    await house.ok("POST", f"/stays/{leaver}/end", {"on": "2025-10-01"})
    assert code(await house.charge()) == (409, "nobody_to_charge")  # Ana counts where she lives last; Bo left on the first day
    assert (await house.charge(hostel=house.two)).json() == {"charged": 1}
    assert await house.balance(house.ana) == 3000 and await house.balance(house.bo) == 0


async def test_a_charged_hostel_stays_on_record(house):
    new = (await house.ok("POST", "", {"name": "Block C"}))["id"]
    await house.ok("POST", f"/{new}/rooms", {"numbers": ["1"], "beds": 1, "monthly_fee": 4000})
    room, = (await house.ok("GET", f"/{new}"))["room_list"]
    stay = await house.placed(house.ana, room["id"], "2025-10-10")
    assert (await house.charge(hostel=new)).json() == {"charged": 1}
    # The room was wrong, so nobody ever lived in Block C, but its bill is there
    await house.ok("POST", f"/stays/{stay}/move", {"room_id": house.r1, "on": "2025-10-10"})
    await house.ok("DELETE", f"/rooms/{room['id']}")
    assert code(await house.send("DELETE", f"/{new}")) == (409, "hostel_was_charged")
    bill, = (await house.ok("GET", "/bills"))["bills"]
    await house.ok("POST", f"/bills/{bill['id']}/undo", {"reason": "Wrong hostel"})
    await house.ok("DELETE", f"/{new}")


async def test_only_the_office(house, factory, auth_headers, db):
    other = auth_headers(await factory.admin(permissions=["manage_students"]))
    await db.commit()
    for headers in (other, house.a):
        for path in ("", f"/{house.one}", "/stays", "/bills"):
            assert (await house.send("GET", path, headers=headers)).status_code == 403, path
        assert (await house.send("POST", "", {"name": "X"}, headers=headers)).status_code == 403
    assert await house.ok("GET", "/me", headers=house.a) == {"place": None, "history": []}
