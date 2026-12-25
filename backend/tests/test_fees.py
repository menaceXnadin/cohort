"""Fees (DOMAIN_RULES §13): class fees, charging, one student's account, payments and receipts."""
from __future__ import annotations

from datetime import date, datetime
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.models import AuditLog, EnhancedNotification

pytestmark = pytest.mark.integration

URL = "/api/fees"
NOW = datetime(2025, 10, 1, 9, 0)


@pytest.fixture
async def office(client, db, factory, frozen_now, auth_headers):
    """Ana and Bo are in semester 1 and Dev in semester 2 of a faculty; Eve is in another one. `admin` manages fees."""
    class O:
        pass

    o = O()
    o.clock = frozen_now(NOW)
    o.faculty, o.law = await factory.faculty(name="Science"), await factory.faculty(name="Law")
    o.ana, o.bo, o.dev, o.eve = [
        await factory.student(faculty=f, semester=s, full_name=n, enrolled_on=date(2025, 1, 1))
        for n, f, s in (("Ana", o.faculty, 1), ("Bo", o.faculty, 1), ("Dev", o.faculty, 2), ("Eve", o.law, 1))]
    o.autumn = await factory.term(start_date="2025-09-01", end_date="2026-01-16", semester_name="Autumn")
    o.spring = await factory.term(start_date="2026-02-01", end_date="2026-06-15", semester_name="Spring", semester_number=2)
    o.admin = auth_headers(await factory.admin(permissions=["manage_fees"]))
    o.other = auth_headers(await factory.admin(permissions=["manage_students"]))
    o.a, o.b = auth_headers(o.ana), auth_headers(o.bo)
    await db.commit()

    async def send(method, path, /, body=None, headers=None, **params):
        return await client.request(method, f"{URL}{path}", headers=headers or o.admin, json=body, params=params)

    async def ok(method, path, /, body=None, **kw):
        res = await send(method, path, body, **kw)
        assert res.status_code == 200, res.text
        return res.json()

    async def add(**over):
        return await send("POST", "", {"term_id": o.autumn.id, "faculty_ids": [o.faculty.id], "semesters": [1], "name": "Tuition",
                                       "amount": 50000, "due_on": "2025-10-15", **over})

    async def fees(**params):
        return (await ok("GET", "", **params))["fees"]

    async def charged(**over):
        assert (await add(**over)).status_code == 200
        fee = max(f["id"] for f in await fees(term_id=over.get("term_id", o.autumn.id)))
        await ok("POST", f"/{fee}/charge")
        return fee

    async def account(student=None):
        return await ok("GET", f"/students/{(student or o.ana).id}")

    async def pay(amount, student=None, **over):
        return await send("POST", f"/students/{(student or o.ana).id}/payments",
                          {"amount": amount, "method": "cash", "paid_on": "2025-10-01", "request_id": str(uuid4()), **over})

    async def adjust(kind, amount, student=None, **over):
        return await send("POST", f"/students/{(student or o.ana).id}/charges", {"kind": kind, "description": "Extra", "amount": amount, **over})

    o.send, o.ok, o.add, o.fees, o.charged, o.account, o.pay, o.adjust = send, ok, add, fees, charged, account, pay, adjust
    return o


def code(res):
    return res.status_code, res.json()["detail"]["code"]


def sums(account):
    return {k: account[k] for k in ("charged", "discounts", "paid", "balance", "overdue")}


async def test_from_the_fee_to_the_receipt(client, db, office):
    assert (await office.add()).json() == {"added": 1}
    fee, = await office.fees()
    assert (fee["charged"], fee["to_charge"]) == (0, 2)
    assert (await office.account())["balance"] == 0  # setting a fee charges nobody
    assert await office.ok("POST", f"/{fee['id']}/charge") == {"charged": 2}
    fee, = await office.fees()
    assert (fee["charged"], fee["to_charge"]) == (2, 0)

    res = await office.pay(20000.5, method="bank", reference=" TX-9 ")
    assert res.status_code == 200 and res.json()["receipt_no"] == 1
    seen = await office.account()
    assert sums(seen) == {"charged": 50000, "discounts": 0, "paid": 20000.5, "balance": 29999.5, "overdue": 0}
    assert seen["next_due"] == {"due_on": "2025-10-15", "amount": 29999.5}

    mine = await office.ok("GET", "/me", headers=office.a)
    assert mine["balance"] == 29999.5 and mine["payments"][0]["receipt_no"] == 1
    assert "received_by" not in mine["payments"][0] and "added_by" not in mine["charges"][0]
    receipt = await office.ok("GET", f"/me/payments/{res.json()['id']}", headers=office.a)
    assert receipt["student"]["name"] == "Ana" and receipt["reference"] == "TX-9" and receipt["amount"] == 20000.5
    assert code(await office.send("GET", f"/me/payments/{res.json()['id']}", headers=office.b)) == (404, "payment_not_found")

    told = (await db.execute(select(EnhancedNotification.title).where(
        EnhancedNotification.target_user_id == office.ana.user_id).order_by(EnhancedNotification.id))).scalars().all()
    assert told == ["New fee", "Payment received"]
    log = (await db.execute(select(AuditLog.summary).where(AuditLog.entity_type.like("fee%")).order_by(AuditLog.id))).scalars().all()
    assert log == ["Added fee Tuition, Science semester 1", "Charged the class with fee Tuition, Science semester 1",
                   f"Added payment receipt 1 of Ana ({office.ana.student_id})"]


async def test_only_the_office_sees_fees(client, office):
    fee = await office.charged()
    paid = (await office.pay(100)).json()["id"]
    body = {"name": "X", "amount": 1, "due_on": "2025-10-15"}
    for headers in (office.other, office.a):
        for method, path, data in (("GET", "", None), ("GET", "/students", None), ("GET", f"/students/{office.ana.id}", None),
                                   ("GET", "/payments", None), ("GET", f"/payments/{paid}", None), ("PUT", f"/{fee}", body),
                                   ("DELETE", f"/{fee}", None), ("POST", f"/{fee}/charge", None)):
            assert (await office.send(method, path, data, headers=headers)).status_code == 403, (method, path)
    assert (await office.send("GET", "/me")).status_code == 403


async def test_one_fee_for_many_classes(office, db, factory):
    short = await factory.faculty(name="Short", duration_semesters=4)
    await db.commit()
    res = await office.add(faculty_ids=[office.faculty.id, office.law.id, short.id], semesters=[1, 2, 8])
    assert res.json() == {"added": 8}  # the short one has no semester 8
    assert code(await office.add(name="TUITION", semesters=[2, 3])) == (409, "fee_exists")
    assert len(await office.fees()) == 8 and len(await office.fees(faculty_id=short.id)) == 2 and len(await office.fees(semester=1)) == 3
    assert code(await office.add(faculty_ids=[short.id], semesters=[7])) == (422, "no_such_class")
    assert code(await office.add(name="Lab", due_on="2035-10-15")) == (422, "invalid_due_date")
    assert code(await office.add(name="Lab", term_id=9999)) == (404, "term_not_found")
    assert code(await office.add(name="Lab", faculty_ids=[9999])) == (404, "faculty_not_found")
    for bad in ({"amount": 0}, {"amount": -5}, {"amount": 1.234}, {"name": " "}, {"semesters": [9]}, {"faculty_ids": []}):
        assert (await office.add(**bad)).status_code == 422


async def test_charging_again_only_reaches_newcomers(office, db, factory):
    fee = await office.charged()
    assert await office.ok("POST", f"/{fee}/charge") == {"charged": 0}
    new = await factory.student(faculty=office.faculty, semester=1, full_name="Cy", enrolled_on=date(2025, 9, 20))
    await factory.student(faculty=office.faculty, semester=1, is_active=False, enrolled_on=date(2025, 1, 1))
    await db.commit()
    assert (await office.fees())[0]["to_charge"] == 1
    assert await office.ok("POST", f"/{fee}/charge") == {"charged": 1}
    assert (await office.account(new))["balance"] == 50000
    assert (await office.account(office.dev))["balance"] == 0


async def test_a_coming_term_cannot_be_charged(office):
    assert (await office.add(term_id=office.spring.id, due_on="2026-02-15")).status_code == 200
    page = await office.ok("GET", "", term_id=office.spring.id)
    assert page["starts_on"] == "2026-02-01" and page["fees"][0]["to_charge"] is None
    assert code(await office.send("POST", f"/{page['fees'][0]['id']}/charge")) == (409, "term_not_started")


async def test_changing_and_taking_back_a_fee(office, db):
    fee = await office.charged()
    body = {"name": "Tuition", "amount": 50000, "due_on": "2025-10-15"}
    assert code(await office.send("PUT", f"/{fee}", {**body, "amount": 40000})) == (409, "fee_charged")
    assert code(await office.send("DELETE", f"/{fee}")) == (409, "fee_charged")
    await office.ok("PUT", f"/{fee}", {**body, "due_on": "2025-11-01"})
    assert (await office.account())["charges"][0]["due_on"] == "2025-11-01"

    await office.pay(10000)
    assert (await office.send("POST", f"/{fee}/undo", {"reason": " "})).status_code == 422
    assert await office.ok("POST", f"/{fee}/undo", {"reason": "Wrong amount"}) == {"cancelled": 2}
    seen = await office.account()
    assert seen["balance"] == -10000 and seen["charges"][0]["cancelled"] and seen["charges"][0]["cancel_reason"] == "Wrong amount"
    assert (await office.ok("GET", "/me", headers=office.a))["charges"] == []
    assert code(await office.send("POST", f"/{fee}/undo", {"reason": "Again"})) == (409, "not_charged")

    await office.ok("PUT", f"/{fee}", {**body, "amount": 40000})
    assert await office.ok("POST", f"/{fee}/charge") == {"charged": 2}
    assert (await office.account())["balance"] == 30000  # the earlier payment counts
    await office.ok("POST", f"/{fee}/undo", {"reason": "No fee this term"})
    await office.ok("DELETE", f"/{fee}")
    assert len((await office.account())["charges"]) == 2  # what happened stays on record


async def test_payments_cover_the_oldest_due_date_first(office, frozen_now):
    await office.charged(name="Lab", amount=1000, due_on="2025-12-01")
    await office.charged(amount=5000)
    await office.pay(1500)
    await office.adjust("discount", 500)
    frozen_now(datetime(2025, 10, 15, 23, 0))
    assert (await office.account())["overdue"] == 0  # the due day itself is still in time
    frozen_now(datetime(2025, 10, 16, 0, 30))
    seen = await office.account()
    assert sums(seen) == {"charged": 6000, "discounts": 500, "paid": 1500, "balance": 4000, "overdue": 3000}
    assert {c["description"]: c["open"] for c in seen["charges"]} == {"Lab": 1000, "Tuition": 3000, "Extra": 0}
    assert seen["next_due"] == {"due_on": "2025-12-01", "amount": 1000}

    page = await office.ok("GET", "/students", status="overdue")
    assert [(s["name"], s["balance"], s["overdue"]) for s in page["students"]] == [("Bo", 6000, 5000), ("Ana", 4000, 3000)]
    assert (page["total"], page["owed"], page["overdue"]) == (2, 10000, 8000)


async def test_who_owes(office):
    await office.charged(amount=5000)
    await office.pay(5000)
    await office.pay(700, office.dev, allow_credit=True)
    names = lambda page: [s["name"] for s in page["students"]]
    assert names(await office.ok("GET", "/students", status="owing")) == ["Bo"]
    assert names(await office.ok("GET", "/students", status="credit")) == ["Dev"]
    everyone = await office.ok("GET", "/students")
    assert everyone["total"] == 4 and everyone["owed"] == 5000
    assert names(await office.ok("GET", "/students", faculty_id=office.law.id)) == ["Eve"]
    assert names(await office.ok("GET", "/students", search=office.ana.student_id)) == ["Ana"]
    assert names(await office.ok("GET", "/students", limit=1, skip=1)) != names(await office.ok("GET", "/students", limit=1))


async def test_paying_too_much_needs_a_yes(office):
    await office.charged(amount=5000)
    res = await office.pay(5000.01)
    assert code(res) == (409, "more_than_owed") and res.json()["detail"]["details"]["balance"] == 5000
    assert (await office.pay(6000, allow_credit=True)).status_code == 200
    await office.charged(name="Lab", amount=1500)
    assert (await office.account())["balance"] == 500  # the credit is used
    assert code(await office.pay(1, paid_on="2025-10-02")) == (422, "paid_in_future")
    for bad in ({"amount": 0}, {"method": "crypto"}, {"request_id": "x"}):
        assert (await office.pay(**{"amount": 1, **bad})).status_code == 422
    assert code(await office.send("GET", "/students/9999")) == (404, "student_not_found")


async def test_sending_a_payment_twice_records_it_once(office):
    await office.charged(amount=5000)
    key = str(uuid4())
    first, again = await office.pay(1000, request_id=key), await office.pay(1000, request_id=key)
    assert first.json() == again.json()
    assert (await office.account())["paid"] == 1000
    assert code(await office.pay(2000, request_id=key)) == (409, "already_recorded")
    assert (await office.pay(1000)).json()["receipt_no"] == 2


async def test_cancelling_a_payment(office):
    await office.charged(amount=5000)
    first = (await office.pay(1000)).json()["id"]
    await office.pay(300, office.bo, method="bank")
    await office.ok("POST", f"/payments/{first}/cancel", {"reason": "Wrong student"})
    assert code(await office.send("POST", f"/payments/{first}/cancel", {"reason": "Again"})) == (409, "already_cancelled")
    assert (await office.account())["balance"] == 5000
    assert (await office.ok("GET", f"/me/payments/{first}", headers=office.a))["cancelled"]
    assert (await office.pay(1000)).json()["receipt_no"] == 3  # numbers are never used again

    day = await office.ok("GET", "/payments")
    assert [(p["receipt_no"], p["cancelled"]) for p in day["payments"]] == [(3, False), (2, False), (1, True)]
    assert (day["total"], day["amount"]) == (3, 1300)
    assert day["by_method"] == [{"method": "bank", "amount": 300}, {"method": "cash", "amount": 1000}]
    assert (await office.ok("GET", "/payments", method="bank"))["amount"] == 300
    assert (await office.ok("GET", "/payments", search="1"))["payments"]
    assert (await office.ok("GET", "/payments", **{"from": "2025-09-01", "to": "2025-09-30"}))["total"] == 0


async def test_charge_or_discount_for_one_student(office):
    fee = await office.charged(amount=5000)
    assert code(await office.adjust("charge", 200)) == (422, "due_date_required")
    extra = (await office.adjust("charge", 200, due_on="2025-10-20")).json()["id"]
    assert code(await office.adjust("discount", 9999)) == (409, "more_than_owed")
    assert (await office.adjust("discount", 5200)).status_code == 200  # a full scholarship
    seen = await office.account()
    assert seen["balance"] == 0 and seen["next_due"] is None
    await office.ok("POST", f"/charges/{extra}/cancel", {"reason": "Mistake"})
    assert (await office.account())["balance"] == -200
    of_class = next(c for c in seen["charges"] if c["description"] == "Tuition")
    assert not of_class["can_cancel"]
    assert code(await office.send("POST", f"/charges/{of_class['id']}/cancel", {"reason": "No"})) == (409, "class_fee")
    assert (await office.fees())[0]["id"] == fee


async def test_a_faculty_with_fees_stays(client, office, auth_headers, factory, db):
    await office.add(faculty_ids=[office.law.id])
    boss = auth_headers(await factory.admin())
    await db.commit()
    res = await client.get(f"/api/faculties/{office.law.id}/cascade-preview", headers=boss)
    assert res.status_code == 200 and "fees" in res.text
