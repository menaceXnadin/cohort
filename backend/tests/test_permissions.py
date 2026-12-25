"""What each administrator may change (docs/system/domain-rules.md §9)."""
import pytest

from app.core.permissions import ALL_PERMISSIONS
from tests.test_route_guards import PUBLIC_MUTATING_ROUTES, _dependency_calls, _mutating_routes

#: Writes without a permission guard, and why.
WITHOUT_PERMISSION = {
    ("POST", "/api/auth/logout"): "own session",
    ("POST", "/api/auth/refresh-token"): "own session",
    ("POST", "/api/auth/change-password"): "own password",
    ("POST", "/api/auth/admin/generate-reset-link"): "depends on whose password; tested below",
    ("PUT", "/api/students/{student_id}"): "students edit themselves; admins tested below",
    ("PUT", "/api/teachers/me"): "own profile",
    ("POST", "/api/leave"): "own leave",
    ("POST", "/api/leave/{leave_id}/withdraw"): "own leave",
    ("POST", "/api/library/me/loans/{loan_id}/renew"): "own loan",
    ("PUT", "/api/calendar/settings"): "own calendar view",
    ("POST", "/api/calendar/settings"): "own calendar view",
    ("POST", "/api/calendar/events/{event_id}/attendance"): "students mark themselves; refuses everyone else",
    ("POST", "/api/face-recognition/live-recognition"): "recognises a face, changes nothing",
    ("POST", "/api/face-recognition/verify-face"): "compares faces, changes nothing",
    ("POST", "/api/face-recognition/detect-faces"): "finds faces, changes nothing",
    ("PUT", "/api/guardian/students/{student_id}/email-updates"): "own emails",
    ("PUT", "/api/notifications/{notification_id}/read"): "own inbox",
    ("POST", "/api/notifications/{notification_id}/mark-read"): "own inbox",
    ("POST", "/api/notifications/{notification_id}/dismiss"): "own inbox",
    ("POST", "/api/notifications/dismiss-all"): "own inbox",
}


def test_every_admin_write_needs_a_permission(app):
    from app.api import dependencies

    other_portals = {dependencies.get_current_student, dependencies.get_current_teacher}
    unguarded = set()
    for method, route in _mutating_routes(app):
        calls = set(_dependency_calls(route.dependant))
        if (method, route.path) in PUBLIC_MUTATING_ROUTES or calls & other_portals:
            continue
        named = {getattr(call, "permission", None) for call in calls} - {None}
        assert named <= set(ALL_PERMISSIONS), f"{method} {route.path} asks for an unknown permission"
        if not named:
            unguarded.add((method, route.path))
    assert unguarded == set(WITHOUT_PERMISSION)


async def test_admin_without_the_permission_can_look_but_not_change(client, factory, auth_headers):
    student = await factory.student()
    reader = auth_headers(await factory.admin(permissions=["manage_settings"]))
    assert (await client.get("/api/students/", headers=reader)).status_code == 200
    for method, url, body in (
        ("PUT", f"/api/students/{student.id}", {"semester": 4}),
        ("DELETE", f"/api/students/{student.id}", None),
        ("POST", "/api/faculties/", {"name": "Law"}),
        ("POST", "/api/attendance", {}),
    ):
        res = await client.request(method, url, headers=reader, json=body)
        assert res.status_code == 403, (method, url, res.text)
        assert res.json()["detail"]["code"] == "permission_required"

    writer = auth_headers(await factory.admin(permissions=["manage_students"]))
    assert (await client.put(f"/api/students/{student.id}", headers=writer, json={"semester": 4})).status_code == 200


async def test_reading_admins_and_the_change_log_needs_permission(client, factory, auth_headers):
    nobody = auth_headers(await factory.admin(permissions=[]))
    assert (await client.get("/api/admins/", headers=nobody)).status_code == 403
    assert (await client.get("/api/audit-log", headers=nobody)).status_code == 403
    assert (await client.get("/api/admins/me", headers=nobody)).json()["permissions"] == []


async def test_reset_links_need_the_permission_for_that_kind_of_account(client, factory, auth_headers):
    student, teacher, boss = await factory.student(), await factory.teacher(), await factory.admin()
    clerk = auth_headers(await factory.admin(permissions=["manage_students"]))

    async def reset(who):
        return (await client.post("/api/auth/admin/generate-reset-link", headers=clerk,
                                  json={"email": who.user.email})).status_code

    assert [await reset(student), await reset(teacher), await reset(boss)] == [200, 403, 403]

    for who in (student, teacher, boss):
        await client.post("/api/auth/forgot-password", json={"email": who.user.email})
    listed = (await client.get("/api/auth/admin/reset-requests", headers=clerk)).json()["requests"]
    assert {r["email"] for r in listed} == {student.user.email}


async def test_sign_in_and_me_carry_the_permissions(client, factory, default_password):
    admin = await factory.admin(permissions=["manage_students", "an_old_name"])
    res = await client.post("/api/auth/login", json={"email": admin.user.email, "password": default_password})
    assert res.json()["user"]["permissions"] == ["manage_students"]
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {res.json()['access_token']}"})
    assert me.json()["permissions"] == ["manage_students"]


async def test_managing_admins(client, factory, auth_headers):
    boss = await factory.admin()
    h = auth_headers(boss)
    body = {"name": "Clerk", "permissions": ["manage_students"],
            "user": {"email": "clerk@example.com", "full_name": "Clerk", "password": "long-enough-1"}}
    created = await client.post("/api/admins/", headers=h, json=body)
    assert created.status_code == 200, created.text
    clerk = created.json()
    assert clerk["permissions"] == ["manage_students"] and clerk["admin_id"]
    assert (await client.post("/api/admins/", headers=h, json=body)).status_code == 400

    async def sign_in():
        return await client.post("/api/auth/login", json={"email": "clerk@example.com", "password": "long-enough-1"})

    session = {"Authorization": f"Bearer {(await sign_in()).json()['access_token']}"}
    url = f"/api/admins/{clerk['id']}"
    res = await client.put(url, headers=h, json={"permissions": ["view_audit_log"]})
    assert res.json()["permissions"] == ["view_audit_log"] and res.json()["name"] == "Clerk"
    assert (await client.get("/api/audit-log", headers=session)).status_code == 200  # takes effect at once
    assert (await client.put(url, headers=h, json={"permissions": ["rule_the_world"]})).status_code == 422

    assert (await client.delete(url, headers=h)).status_code == 200
    assert (await client.get("/api/auth/me", headers=session)).status_code == 401
    assert (await sign_in()).status_code == 401
    assert (await client.put(url, headers=h, json={"is_active": True})).json()["user"]["is_active"] is True
    assert (await sign_in()).status_code == 200


@pytest.mark.parametrize("body", [{"permissions": []}, {"is_active": False}])
async def test_admins_cannot_lock_themselves_out(client, factory, auth_headers, body):
    boss = await factory.admin()
    assert (await client.put(f"/api/admins/{boss.id}", headers=auth_headers(boss), json=body)).status_code == 400
    assert (await client.delete(f"/api/admins/{boss.id}", headers=auth_headers(boss))).status_code == 400
    # Changing the rest of the own profile, with the permissions echoed back, is fine.
    res = await client.put(f"/api/admins/{boss.id}", headers=auth_headers(boss),
                           json={"name": "New Name", "permissions": boss.permissions})
    assert res.status_code == 200 and res.json()["user"]["full_name"] == "New Name"
