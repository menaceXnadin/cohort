"""Library (DOMAIN_RULES §16): catalogue, lending, returns, fines on the fee account, renewals, reminders."""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select, text

from app.models import AuditLog, EnhancedNotification
from app.services import library

pytestmark = pytest.mark.integration

URL = "/api/library"
NOW = datetime(2025, 10, 1, 9, 0)
ISBN = "978-0-262-03384-8"


@pytest.fixture
async def desk(client, db, factory, frozen_now, auth_headers):
    """Ana and Bo are students, Tara teaches. `admin` runs the library, `fees` the fees."""
    class D:
        pass

    d = D()
    d.clock = frozen_now(NOW)
    d.ana, d.bo = [await factory.student(full_name=n, enrolled_on=date(2025, 1, 1)) for n in ("Ana", "Bo")]
    d.tara = await factory.teacher(full_name="Tara")
    d.admin = auth_headers(await factory.admin(permissions=["manage_library"]))
    d.fees = auth_headers(await factory.admin(permissions=["manage_fees"]))
    d.a, d.b, d.t = auth_headers(d.ana), auth_headers(d.bo), auth_headers(d.tara)
    await db.commit()

    async def send(method, path, /, body=None, headers=None, url=URL, **params):
        return await client.request(method, f"{url}{path}", headers=headers or d.admin, json=body, params=params)

    async def ok(method, path, /, body=None, **kw):
        res = await send(method, path, body, **kw)
        assert res.status_code == 200, res.text
        return res.json()

    async def book(title="Algorithms", **over):
        return await ok("POST", "/books", {"title": title, "authors": "Cormen", "count": 1, **over})

    async def lend(number, who=None):
        return await send("POST", "/loans", {"user_id": (who or d.ana).user_id, "number": number})

    async def back(number, **over):
        return await send("POST", "/returns", {"number": number, **over})

    async def owed(student=None):
        return await ok("GET", f"/students/{(student or d.ana).id}", headers=d.fees, url="/api/fees")

    d.send, d.ok, d.book, d.lend, d.back, d.owed = send, ok, book, lend, back, owed
    return d


def code(res):
    return res.status_code, res.json()["detail"]["code"]


async def test_catalogue(db, desk):
    made = await desk.book(isbn=ISBN, category="Computing", count=2, price=900)
    assert made["numbers"] == ["000001", "000002"]
    other = await desk.book("Physics 100%", category="computing", count=0, numbers=[" ab-7 ", "9780262033848"])
    assert other["numbers"] == ["AB-7", "9780262033848"]
    # a barcode as a number doesn't move the count
    assert (await desk.ok("POST", f"/books/{made['id']}/copies", {"count": 1}))["numbers"] == ["000003"]

    seen = await desk.ok("GET", "/books", headers=desk.a)
    assert [(b["title"], b["copies"], b["available"]) for b in seen["books"]] == [("Algorithms", 3, 3), ("Physics 100%", 2, 2)]
    assert seen["categories"] == ["Computing"]  # joined the spelling that was there
    for search in ("algo", "CORMEN", ISBN, "9780262033848", "000002"):
        assert "Algorithms" in [b["title"] for b in (await desk.ok("GET", "/books", search=search))["books"]]
    assert [b["title"] for b in (await desk.ok("GET", "/books", search="0%"))["books"]] == ["Physics 100%"]

    assert code(await desk.send("POST", "/books", {"title": "Same", "authors": "X", "isbn": ISBN})) == (409, "book_exists")
    assert code(await desk.send("POST", "/books", {"title": "Bad", "authors": "X", "isbn": "9780262033849"})) == (422, "invalid_isbn")
    assert code(await desk.send("POST", "/books", {"title": "Dup", "authors": "X", "numbers": ["ab-7"]})) == (409, "number_exists")
    assert (await desk.ok("GET", "/books"))["total"] == 2  # a refused copy adds no book either
    assert (await desk.ok("POST", "/books", {"title": "Old", "authors": "X", "isbn": "0-8044-2957-X"}))["numbers"] == []
    assert (await desk.ok("GET", "/books"))["total"] == 3
    assert (await desk.ok("GET", "/books", headers=desk.a))["total"] == 2  # readers don't see a book without copies

    await desk.ok("PUT", f"/books/{made['id']}", {"title": "Algorithms, again", "authors": "Cormen", "isbn": ISBN})
    book = await desk.ok("GET", f"/books/{made['id']}")
    assert book["title"] == "Algorithms, again" and [c["number"] for c in book["copy_list"]] == ["000001", "000002", "000003"]
    log = (await db.execute(select(AuditLog.summary).where(AuditLog.entity_type.like("book%")).order_by(AuditLog.id))).scalars().all()
    assert log[:2] == ["Added book Algorithms", "Added copy 000001 of Algorithms"]


async def test_lend_and_return(db, desk):
    book = await desk.book(count=2)
    res = await desk.lend("000001")
    assert res.status_code == 200 and res.json()["due_on"] == "2025-10-15"
    assert code(await desk.lend("000001")) == (409, "copy_is_lent")
    assert code(await desk.lend("000001", desk.bo)) == (409, "copy_is_lent")
    assert code(await desk.lend("999")) == (404, "copy_not_found")
    assert (await desk.lend("000002", desk.tara)).json()["due_on"] == "2025-11-30"

    row, = (await desk.ok("GET", "/books", headers=desk.b))["books"]
    assert (row["copies"], row["available"]) == (2, 0)
    assert (await desk.ok("GET", "/books", available=True))["total"] == 0
    assert [c["lent"]["to"] for c in (await desk.ok("GET", f"/books/{book['id']}"))["copy_list"]] == ["Ana", "Tara"]

    mine = await desk.ok("GET", "/me", headers=desk.a)
    assert mine["limit"] == 4 and [b["number"] for b in mine["loans"]] == ["000001"]
    assert "borrower" not in mine["loans"][0]
    desk.clock.set(datetime(2025, 10, 15, 16, 0))  # the due day itself is in time
    assert (await desk.back("000001")).json() == {"title": "Algorithms", "number": "000001", "name": "Ana", "days_late": 0, "charged": 0}
    assert code(await desk.back("000001")) == (409, "not_lent")
    mine = await desk.ok("GET", "/me", headers=desk.a)
    assert mine["loans"] == [] and mine["history"][0]["closed_on"] == "2025-10-15"
    assert (await desk.lend("000001", desk.bo)).status_code == 200


async def test_late_return_goes_on_the_fee_account(desk):
    await desk.book(count=3)
    for number, who in (("000001", desk.ana), ("000002", desk.bo), ("000003", desk.tara)):
        assert (await desk.lend(number, who)).status_code == 200
    desk.clock.set(datetime(2025, 10, 18, 9, 0))
    loan, = (await desk.ok("GET", "/me", headers=desk.a))["loans"]
    assert (loan["days_late"], loan["fine"], loan["can_renew"]) == (3, 15, False)
    assert (await desk.ok("GET", "/loans", status="overdue"))["total"] == 2
    assert code(await desk.lend("000003")) == (409, "copy_is_lent")

    res = await desk.back("000001")
    assert code(res) == (409, "fine_due")
    assert res.json()["detail"]["details"] == {"name": "Ana", "title": "Algorithms", "number": "000001", "days_late": 3, "fine": 15}
    assert (await desk.ok("GET", "/me", headers=desk.a))["loans"]  # nothing happened yet
    assert (await desk.back("000001", fine="charge")).json()["charged"] == 15
    account = await desk.owed()
    charge, = account["charges"]
    assert account["balance"] == 15 and (charge["description"], charge["due_on"]) == ("Late return (3 days): Algorithms", "2025-11-01")
    # The fees office takes it back: the library stops showing it
    assert (await desk.ok("GET", "/me", headers=desk.a))["history"][0]["fine"] == 15
    await desk.ok("POST", f"/charges/{charge['id']}/cancel", {"reason": "Library was closed"}, headers=desk.fees, url="/api/fees")
    assert (await desk.ok("GET", "/me", headers=desk.a))["history"][0]["fine"] == 0

    assert code(await desk.back("000002", fine="waive")) == (422, "note_required")
    await desk.ok("POST", "/returns", {"number": "000002", "fine": "waive", "note": "Was ill"})
    assert (await desk.owed(desk.bo))["charges"] == []
    assert (await desk.ok("GET", "/loans", status="closed", search="Bo"))["loans"][0]["note"] == "Was ill"

    desk.clock.set(datetime(2025, 12, 30, 9, 0))  # a teacher is late but never pays
    assert (await desk.back("000003")).json()["charged"] == 0


async def test_limits(db, desk):
    await desk.ok("PUT", "/rules", {"student_books": 2, "max_fine": 20, "fine_per_day": 7.5})
    await desk.book(count=4)
    assert [(await desk.lend(f"00000{i}")).status_code for i in (1, 2)] == [200, 200]
    assert code(await desk.lend("000003")) == (409, "limit_reached")
    await desk.back("000002")
    desk.clock.set(datetime(2025, 11, 1, 9, 0))
    assert code(await desk.lend("000003")) == (409, "has_overdue")
    assert (await desk.back("000001", fine="charge")).json()["charged"] == 20  # not more than the limit
    assert (await desk.send("PUT", "/rules", {"student_books": 0})).status_code == 422

    await db.execute(text("UPDATE students SET graduated_on = '2025-10-20' WHERE id = :i"), {"i": desk.ana.id})
    await db.commit()
    assert code(await desk.lend("000003")) == (409, "borrower_left")
    assert (await desk.ok("GET", "/borrowers", search="Ana"))["borrowers"] == []
    found, = (await desk.ok("GET", "/borrowers", search=desk.tara.teacher_id))["borrowers"]
    assert (found["name"], found["is_student"], found["number"]) == ("Tara", False, desk.tara.teacher_id)
    assert (await desk.ok("GET", f"/borrowers/{desk.bo.user_id}"))["limit"] == 2


async def test_renewing(desk):
    await desk.book(count=2)
    loan = (await desk.lend("000001")).json()["id"]
    assert code(await desk.send("POST", f"/me/loans/{loan}/renew", headers=desk.a)) == (409, "too_early")
    desk.clock.set(datetime(2025, 10, 10, 9, 0))
    assert code(await desk.send("POST", f"/me/loans/{loan}/renew", headers=desk.b)) == (404, "loan_not_found")
    assert await desk.ok("POST", f"/me/loans/{loan}/renew", headers=desk.a) == {"due_on": "2025-10-24"}
    desk.clock.set(datetime(2025, 10, 24, 9, 0))
    assert await desk.ok("POST", f"/loans/{loan}/renew") == {"due_on": "2025-11-07"}
    desk.clock.set(datetime(2025, 11, 1, 9, 0))
    assert code(await desk.send("POST", f"/loans/{loan}/renew")) == (409, "no_renewals_left")
    late = (await desk.lend("000002", desk.bo)).json()["id"]
    desk.clock.set(datetime(2025, 11, 16, 9, 0))
    assert code(await desk.send("POST", f"/me/loans/{late}/renew", headers=desk.b)) == (409, "is_overdue")


async def test_lost_and_withdrawn(desk):
    book = await desk.book(count=3, price=900)
    loan = (await desk.lend("000001")).json()["id"]
    first, second, third = (await desk.ok("GET", f"/books/{book['id']}"))["copy_list"]
    assert code(await desk.send("PUT", f"/copies/{first['id']}", {"status": "withdrawn"})) == (409, "copy_is_lent")
    await desk.ok("POST", f"/loans/{loan}/lost", {"amount": 900, "note": "Left on a bus"})
    assert (await desk.owed())["charges"][0]["description"] == "Lost library book: Algorithms"
    assert code(await desk.send("POST", f"/loans/{loan}/lost", {"amount": 0})) == (409, "already_closed")
    assert code(await desk.lend("000001")) == (409, "copy_not_held")
    assert (await desk.ok("GET", "/books"))["books"][0]["copies"] == 2
    await desk.ok("PUT", f"/copies/{first['id']}", {"status": "held"})  # found again
    assert (await desk.lend("000001")).status_code == 200

    teachers = (await desk.lend("000002", desk.tara)).json()["id"]
    assert code(await desk.send("POST", f"/loans/{teachers}/lost", {"amount": 900})) == (422, "no_fee_account")
    await desk.ok("POST", f"/loans/{teachers}/lost", {"amount": 0})

    assert code(await desk.send("DELETE", f"/copies/{second['id']}")) == (409, "copy_was_lent")
    await desk.ok("DELETE", f"/copies/{third['id']}")
    assert code(await desk.send("DELETE", f"/books/{book['id']}")) == (409, "book_was_lent")
    typo = await desk.book("Typo", count=2)
    await desk.ok("DELETE", f"/books/{typo['id']}")
    assert (await desk.ok("GET", "/books"))["total"] == 1


async def test_reminders_are_sent_once(db, desk):
    await desk.book(count=2)
    loan = (await desk.lend("000001")).json()["id"]
    await desk.lend("000002", desk.tara)

    async def told():
        await library.send_reminders(db, batch=1)
        return (await db.execute(select(EnhancedNotification.title).where(
            EnhancedNotification.sender_name == "Library", EnhancedNotification.target_user_id == desk.ana.user_id)
            .order_by(EnhancedNotification.id))).scalars().all()

    assert await told() == []
    desk.clock.set(datetime(2025, 10, 13, 9, 0))
    assert await told() == await told() == ["Library book due soon"]
    await desk.ok("POST", f"/loans/{loan}/renew")  # a new due date is reminded of again
    assert len(await told()) == 1
    desk.clock.set(datetime(2025, 10, 28, 9, 0))
    assert await told() == await told() == ["Library book due soon", "Library book overdue"]


async def test_who_sees_what(desk, factory, auth_headers, db):
    book = await desk.book()
    await desk.lend("000001")
    other = auth_headers(await factory.admin(permissions=["manage_students"]))
    await db.commit()
    for headers in (other, desk.a, desk.t):
        assert (await desk.send("GET", "/books", headers=headers)).status_code == 200
        for path in (f"/books/{book['id']}", "/loans", "/rules", f"/borrowers/{desk.ana.user_id}"):
            assert (await desk.send("GET", path, headers=headers)).status_code == 403, path
        assert (await desk.send("GET", "/borrowers", headers=headers, search="a")).status_code == 403
        assert (await desk.send("POST", "/returns", {"number": "000001"}, headers=headers)).status_code == 403
    assert (await desk.send("GET", "/me", headers=desk.admin)).status_code == 403
    assert (await desk.ok("GET", "/me", headers=desk.t))["fine_per_day"] == 0
