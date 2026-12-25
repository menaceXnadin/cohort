"""Staff (DOMAIN_RULES §18): records, contracts, leave balances, salaries and payslips, who may see what."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select, text

from app.models import AuditLog, EnhancedNotification, User
from app.services import leave

pytestmark = pytest.mark.integration

NOW = datetime(2025, 9, 25, 9, 0)  # September has 30 days, 4 of them Saturdays


def code(res):
    return res.status_code, res.json()["detail"]["code"]


@pytest.fixture
async def office(client, db, factory, frozen_now, auth_headers):
    """Tara teaches, Gita guards the gate and has no account."""
    class H:
        pass

    h = H()
    frozen_now(NOW)
    h.tara = await factory.teacher(full_name="Tara", teacher_id="T-1")
    h.boss = await factory.admin(permissions=["manage_hr"], full_name="Boss", admin_id="A-1")
    h.admin, h.t = auth_headers(h.boss), auth_headers(h.tara)
    await db.commit()

    async def send(method, path, /, body=None, headers=None, url="/api/hr", **params):
        return await client.request(method, f"{url}{path}", headers=headers or h.admin, json=body, params=params)

    async def ok(method, path, /, body=None, **kw):
        res = await send(method, path, body, **kw)
        assert res.status_code == 200, res.text
        return res.json()

    async def contract(staff, salary=30000, start="2025-01-01", end=None, items=(), kind="permanent", title="Lecturer"):
        return await send("POST", f"/staff/{staff}/contracts", {
            "kind": kind, "job_title": title, "starts_on": start, "ends_on": end, "basic_salary": salary,
            "pay_items": [{"label": label, "amount": amount} for label, amount in items]})

    async def hired(staff, *a, **kw):
        res = await contract(staff, *a, **kw)
        assert res.status_code == 200, res.text
        return res.json()["id"]

    async def on_leave(staff, start, end, kind="other"):
        return await send("POST", f"/staff/{staff}/leave", {"leave_type": kind, "start_date": start, "end_date": end, "reason": "Agreed"})

    async def month(first="2025-09-01"):
        return (await ok("POST", "/salaries", {"month": first}))["id"]

    async def slips(run):
        return {p["name"]: p for p in (await ok("GET", f"/salaries/{run}"))["payslips"]}

    async def finish(run):
        return await send("POST", f"/salaries/{run}/finish", {"net": (await ok("GET", f"/salaries/{run}"))["net"]})

    h.teacher = (await ok("POST", "/staff", {"number": "T-1", "user_id": h.tara.user_id}))["id"]
    h.gita = (await ok("POST", "/staff", {"number": "G-7", "full_name": "Gita", "bank_name": "NIC", "bank_account": "0099"}))["id"]
    h.send, h.ok, h.contract, h.hired, h.on_leave, h.month, h.slips, h.finish = send, ok, contract, hired, on_leave, month, slips, finish
    return h


def lines(slip):
    return [(x["label"], x["amount"]) for x in slip["lines"]]


async def test_staff_records(office, db, factory):
    assert code(await office.send("POST", "/staff", {"number": "g-7", "full_name": "Hari"})) == (409, "number_exists")
    assert code(await office.send("POST", "/staff", {"number": "X", "user_id": office.tara.user_id})) == (409, "account_used")
    assert code(await office.send("POST", "/staff", {"number": "X"})) == (422, "name_or_account")
    student = await factory.student()
    assert code(await office.send("POST", "/staff", {"number": "X", "user_id": student.user_id})) == (404, "account_not_found")
    assert [a["number"] for a in (await office.ok("GET", "/accounts", search="boss"))["accounts"]] == ["A-1"]
    assert (await office.ok("GET", "/accounts", search="Tara"))["accounts"] == []

    # Every teacher at once
    await factory.teacher(full_name="Uma", teacher_id="T-2", phone_number="980")
    await factory.teacher(full_name="Gone", teacher_id="T-3", is_active=False)
    assert (await office.ok("GET", "/staff"))["teachers_without_record"] == 1
    assert await office.ok("POST", "/staff/teachers") == {"added": 1}
    assert await office.ok("POST", "/staff/teachers") == {"added": 0}

    # Changing keeps the account's name, and renames who has none
    await office.ok("PUT", f"/staff/{office.gita}", {"number": "G-7", "full_name": "Gita Rai", "bank_account": "0100"})
    await office.ok("PUT", f"/staff/{office.teacher}", {"number": "T-1", "full_name": "Somebody", "pan_number": "555"})
    assert [(s["name"], s["account"], s["state"]) for s in (await office.ok("GET", "/staff"))["staff"]] == [
        ("Gita Rai", None, "no_contract"), ("Tara", "teacher", "no_contract"), ("Uma", "teacher", "no_contract")]
    await office.hired(office.gita, title="Guard")
    await office.ok("DELETE", f"/staff/{office.gita}")  # made by mistake: nothing was paid
    assert (await office.send("GET", f"/staff/{office.gita}")).status_code == 404
    log = (await db.execute(select(AuditLog.summary, AuditLog.changes).where(AuditLog.entity_type.in_(["staff", "staff_contract"])))).all()
    assert "Changed staff record of Gita Rai (G-7)" in [x.summary for x in log]
    assert not any(value in str(x.changes) for x in log for value in ("0099", "0100", "555", "30000"))  # private, not copied


async def test_contracts_follow_each_other(office):
    first = await office.hired(office.teacher, 30000)
    assert code(await office.contract(office.teacher, kind="fixed_term", start="2026-01-01")) == (422, "end_needed")
    assert code(await office.contract(office.teacher, start="2026-01-01", end="2025-12-01")) == (422, "invalid_dates")
    # A raise ends the old contract the day before
    raise_ = await office.hired(office.teacher, 40000, start="2025-10-01", end="2025-11-01", kind="fixed_term")
    seen = await office.ok("GET", f"/staff/{office.teacher}")
    assert [(c["id"], c["ends_on"]) for c in seen["contracts"]] == [(raise_, "2025-11-01"), (first, "2025-09-30")]
    assert (seen["state"], seen["contract_id"]) == ("working", first)
    assert code(await office.contract(office.teacher, start="2024-01-01", end="2025-02-01")) == (409, "overlaps")

    async def shown(show):
        return [s["name"] for s in (await office.ok("GET", "/staff", show=show))["staff"]]

    assert (await shown("working"), await shown("ending"), await shown("no_contract")) == (["Tara"], [], ["Gita"])
    await office.ok("DELETE", f"/contracts/{raise_}")
    assert await shown("ending") == ["Tara"]
    await office.hired(office.gita, start="2025-01-01", end="2025-02-01", kind="fixed_term")
    assert await shown("left") == ["Gita"]
    await office.hired(office.gita, start="2025-12-01")
    assert (await shown("left"), await shown("starting")) == ([], ["Gita"])


async def test_pay_of_a_month(office):
    await office.hired(office.teacher, 30000, items=[("Travel", 3000), ("Provident fund", -1500)])
    await office.hired(office.gita, 15000, start="2025-09-16", title="Guard")
    run = await office.month()
    assert code(await office.send("POST", "/salaries", {"month": "2025-09-01"})) == (409, "month_exists")
    for wrong in ("2025-10-01", "2024-08-01", "2025-08-02"):
        assert code(await office.send("POST", "/salaries", {"month": wrong})) == (422, "invalid_month")
    seen = await office.slips(run)
    assert lines(seen["Tara"]) == [("Basic salary", 30000), ("Travel", 3000), ("Provident fund", -1500)]
    assert (seen["Tara"]["gross"], seen["Tara"]["deductions"], seen["Tara"]["net"]) == (33000, 1500, 31500)
    assert lines(seen["Gita"]) == [("Basic salary (15 of 30 days)", 7500)]

    # One-off pay, and a draft that follows the contracts
    extra = (await office.ok("POST", f"/salaries/{run}/extras", {"staff_id": office.gita, "label": "Advance", "amount": -8000}))["id"]
    assert code(await office.finish(run)) == (409, "negative_pay")
    assert code(await office.send("DELETE", f"/salaries/{run}")) == (409, "has_extras")
    await office.ok("DELETE", f"/extras/{extra}")
    await office.ok("POST", f"/salaries/{run}/extras", {"staff_id": office.gita, "label": "Festival bonus", "amount": 500.5})
    await office.hired(office.teacher, 60000, start="2025-09-16")
    assert lines((await office.slips(run))["Tara"])[0] == ("Basic salary", 45000)
    assert code(await office.send("POST", f"/salaries/{run}/finish", {"net": 1})) == (409, "total_changed")
    found = await office.ok("GET", f"/salaries/{run}", search="guard")
    assert (found["total"], found["people"], found["without_bank"], found["net"]) == (1, 2, 1, 45000 + 1500 - 750 + 8000.5)


async def test_finishing_opening_again_and_paying(office, db):
    contract = await office.hired(office.teacher, 30000)
    await office.hired(office.gita, 15000)
    run = await office.month()
    assert (await office.ok("GET", "/me", headers=office.t))["record"]["payslips"] == []
    assert code(await office.send("PUT", f"/salaries/{run}/paid", {"paid_on": "2025-09-25"})) == (409, "not_finished")
    assert (await office.finish(run)).json() == {"payslips": 2}
    assert code(await office.finish(run)) == (409, "already_finished")
    assert code(await office.send("POST", f"/salaries/{run}/extras", {"staff_id": office.gita, "label": "x", "amount": 1})) == (409, "already_finished")
    told = (await db.execute(select(EnhancedNotification.message).where(EnhancedNotification.target_user_id == office.tara.user_id))).scalars().all()
    assert told == ["Your payslip for September 2025 is ready."]  # no amount in it

    # Who was paid by a contract keeps it; what doesn't touch the pay can change
    terms = {"kind": "permanent", "job_title": "Lecturer", "starts_on": "2025-01-01", "basic_salary": 30000}
    assert code(await office.send("PUT", f"/contracts/{contract}", {**terms, "basic_salary": 1})) == (409, "was_paid")
    assert code(await office.send("DELETE", f"/contracts/{contract}")) == (409, "was_paid")
    await office.ok("PUT", f"/contracts/{contract}", {**terms, "job_title": "Professor", "ends_on": "2025-12-31"})
    assert code(await office.send("DELETE", f"/staff/{office.teacher}")) == (409, "staff_in_use")
    assert (await office.slips(run))["Tara"]["job_title"] == "Lecturer"  # the payslip stays as it was

    await office.ok("POST", f"/salaries/{run}/reopen")
    assert (await office.slips(run))["Tara"]["job_title"] == "Professor"
    await office.finish(run)
    for wrong in ("2025-09-26", "2025-08-31"):
        assert code(await office.send("PUT", f"/salaries/{run}/paid", {"paid_on": wrong})) == (422, "invalid_date")
    await office.ok("PUT", f"/salaries/{run}/paid", {"paid_on": "2025-09-25"})
    assert code(await office.send("POST", f"/salaries/{run}/reopen")) == (409, "already_paid")
    assert (await office.ok("GET", f"/salaries/{run}/transfers"))["transfers"][0] == {
        "number": "G-7", "name": "Gita", "bank_name": "NIC", "bank_account": "0099", "net": 15000}
    assert (await office.ok("GET", "/salaries"))["runs"] == [
        {"id": run, "month": "2025-09-01", "status": "final", "paid_on": "2025-09-25", "people": 2, "net": 45000}]


async def test_leave_beyond_the_allowance_is_unpaid(office, client, db, factory):
    await office.hired(office.teacher, 26000)
    await office.hired(office.gita, 26000)
    run = await office.month()
    # 2025-09-19 is a Friday: Saturday the 20th isn't a working day, Monday the 22nd is a holiday
    await factory.holiday(start_date=date(2025, 9, 22))
    await db.commit()
    first = (await office.ok("POST", f"/staff/{office.gita}/leave", {
        "leave_type": "other", "start_date": "2025-09-19", "end_date": "2025-09-23", "reason": "Away"}))["id"]
    assert code(await office.on_leave(office.gita, "2025-09-23", "2025-09-24")) == (409, "overlapping_leave")
    # 3 of the 25 days the university is open
    assert lines((await office.slips(run))["Gita"]) == [("Basic salary", 26000), ("Unpaid leave (3 days)", -3120)]

    # Sick leave is paid until the days of the year are used up
    allowance = await office.ok("GET", "/leave-allowance")
    assert allowance == {"sick": 12, "family": 12, "official": None, "other": 0}
    await office.ok("PUT", "/leave-allowance", {**allowance, "sick": 4})
    assert (await office.on_leave(office.teacher, "2025-02-02", "2025-02-04", "sick")).status_code == 200
    asked = await office.send("POST", "", {"leave_type": "sick", "start_date": "2025-09-23", "end_date": "2025-09-25", "reason": "Fever"},
                              headers=office.t, url="/api/leave")
    assert lines((await office.slips(run))["Tara"]) == [("Basic salary", 26000)]  # only asked for
    boss = await db.get(User, office.boss.user_id)
    seen = await leave.view(db, asked.json()["id"])
    assert (seen["working_days"], seen["unpaid_days"]) == (3, 2)
    await leave.decide(db, asked.json()["id"], approve=True, note=None, actor=boss)
    await db.commit()
    assert lines((await office.slips(run))["Tara"])[1] == ("Unpaid leave (2 days)", -2080)
    mine = await office.ok("GET", "/me", headers=office.t, url="/api/leave")
    assert mine["balance"][0] == {"leave_type": "sick", "allowed": 4, "used": 6}

    # The office takes back what it recorded, but only from the right person
    assert code(await office.send("POST", f"/staff/{office.teacher}/leave/{first}/cancel", {"reason": "x"})) == (404, "leave_request_not_found")
    await office.ok("POST", f"/staff/{office.gita}/leave/{first}/cancel", {"reason": "Came to work"})
    assert (await office.slips(run))["Gita"]["net"] == 26000
    # A whole month of unpaid leave pays no basic salary
    await office.on_leave(office.gita, "2025-09-01", "2025-09-30")
    assert (await office.slips(run))["Gita"]["net"] == 0


async def test_an_account_made_later(office, db, factory):
    await office.on_leave(office.gita, "2025-09-01", "2025-09-02", "family")
    new = await factory.teacher(full_name="Gita Rai", teacher_id="T-9")
    await db.commit()
    assert code(await office.send("POST", f"/staff/{office.gita}/account", {"user_id": office.tara.user_id})) == (409, "account_used")
    await office.ok("POST", f"/staff/{office.gita}/account", {"user_id": new.user_id})
    seen = await office.ok("GET", f"/staff/{office.gita}")
    assert (seen["name"], seen["account"], len(seen["leave"]), seen["balance"][1]["used"]) == ("Gita Rai", "teacher", 1, 2)
    assert (await db.execute(text("SELECT teacher_id, staff_id FROM leave_requests"))).one() == (new.id, None)
    assert code(await office.send("POST", f"/staff/{office.gita}/account", {"user_id": office.boss.user_id})) == (409, "has_an_account")


async def test_who_sees_what(office, client, factory, auth_headers, db):
    await office.hired(office.teacher, 30000)
    await office.hired(office.gita, 15000)
    run = await office.month()
    await office.finish(run)
    slips = await office.slips(run)
    other_admin, student = await factory.admin(permissions=["manage_teachers"]), await factory.student()
    await db.commit()
    for who in (auth_headers(other_admin), office.t, auth_headers(student)):
        for path in ("/staff", f"/staff/{office.gita}", "/salaries", f"/salaries/{run}", f"/salaries/{run}/transfers",
                     f"/payslips/{slips['Tara']['payslip_id']}", "/leave-allowance"):
            assert (await office.send("GET", path, headers=who)).status_code == 403, path
    mine = (await office.ok("GET", "/me", headers=office.t))["record"]
    assert (mine["name"], mine["contracts"][0]["basic_salary"], "note" in mine["contracts"][0]) == ("Tara", 30000, False)
    own = await office.ok("GET", f"/me/payslips/{mine['payslips'][0]['id']}", headers=office.t)
    assert (own["month"], own["net"]) == ("2025-09-01", 30000)
    assert code(await office.send("GET", f"/me/payslips/{slips['Gita']['payslip_id']}", headers=office.t)) == (404, "payslip_not_found")
    assert (await office.ok("GET", "/me", headers=auth_headers(other_admin))) == {"record": None}
    assert (await office.send("GET", "/me", headers=auth_headers(student))).status_code == 403
