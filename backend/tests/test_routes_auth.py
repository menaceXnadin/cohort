"""Sign-in: sessions that really end, login throttling, password change and reset links
(docs/system/architecture.md, "Sign-in and sessions")."""
from datetime import timedelta

import pytest
from sqlalchemy import text

from app.services import auth_sessions

NEW = "a-brand-new-password"


async def _login(client, user, password):
    return await client.post("/api/auth/login", json={"email": user.email, "password": password})


async def _signed_in(client, user, password):
    res = await _login(client, user, password)
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


async def _status(client, headers):
    return (await client.get("/api/auth/me", headers=headers)).status_code


async def _reset_link(client, headers, user):
    res = await client.post("/api/auth/admin/generate-reset-link", headers=headers, json={"email": user.email})
    assert res.status_code == 200 and res.json()["success"], res.text
    return res.json()["reset_token"]


async def test_logout_ends_this_session_and_its_refreshed_tokens_only(client, factory, default_password):
    user = (await factory.student()).user
    lab_pc = await _signed_in(client, user, default_password)
    phone = await _signed_in(client, user, default_password)
    refreshed = (await client.post("/api/auth/refresh-token", headers=lab_pc)).json()["access_token"]
    copied = {"Authorization": f"Bearer {refreshed}"}
    assert await _status(client, copied) == 200

    assert (await client.post("/api/auth/logout", headers=lab_pc)).status_code == 200

    assert await _status(client, lab_pc) == 401
    assert await _status(client, copied) == 401
    assert (await client.post("/api/auth/refresh-token", headers=copied)).status_code == 401
    assert await _status(client, phone) == 200


async def test_session_has_an_absolute_end_that_refreshing_does_not_move(client, db, factory, default_password):
    user = (await factory.student()).user
    headers = await _signed_in(client, user, default_password)
    before = (await db.execute(text("SELECT expires_at FROM user_sessions WHERE user_id = :u"), {"u": user.id})).scalar()
    assert (await client.post("/api/auth/refresh-token", headers=headers)).status_code == 200
    after = (await db.execute(text("SELECT expires_at FROM user_sessions WHERE user_id = :u"), {"u": user.id})).scalar()
    assert after == before
    await db.execute(text("UPDATE user_sessions SET expires_at = now() - interval '1 minute' WHERE user_id = :u"), {"u": user.id})
    assert await _status(client, headers) == 401


async def test_another_users_session_id_is_rejected(client, factory, default_password, auth_headers):
    from app.core.security import verify_token

    owner, other = (await factory.student()).user, (await factory.student()).user
    headers = await _signed_in(client, owner, default_password)
    sid = verify_token(headers["Authorization"].split()[1])["sid"]
    assert await _status(client, auth_headers(other, sid=sid)) == 401


async def test_repeated_failures_are_throttled_even_with_the_right_password(client, db, factory, default_password):
    user = (await factory.student()).user
    for _ in range(auth_sessions.MAX_FAILURES_EMAIL_AND_IP):
        assert (await _login(client, user, "wrong-password")).status_code == 401
    blocked = await _login(client, user, default_password)
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["Retry-After"]) <= 15 * 60 + 1
    # Someone else at the same address is unaffected, and the block lifts once the window passes.
    assert (await _login(client, (await factory.student()).user, default_password)).status_code == 200
    await db.execute(text("UPDATE login_failures SET created_at = created_at - interval '16 minutes'"))
    assert (await _login(client, user, default_password)).status_code == 200


async def test_failures_from_another_address_do_not_lock_the_owner_out(client, db, factory, default_password):
    user = (await factory.student()).user
    for _ in range(auth_sessions.MAX_FAILURES_EMAIL_AND_IP):
        await auth_sessions.record_login_failure(db, user.email.lower(), "203.0.113.9")
    assert (await _login(client, user, default_password)).status_code == 200


async def test_unknown_account_looks_like_a_wrong_password_and_is_throttled(client):
    body = {"email": "nobody@example.com", "password": "whatever-1"}
    for _ in range(auth_sessions.MAX_FAILURES_EMAIL_AND_IP):
        res = await client.post("/api/auth/login", json=body)
        assert (res.status_code, res.json()["detail"]) == (401, "Incorrect email or password")
    assert (await client.post("/api/auth/login", json=body)).status_code == 429


async def test_change_password_signs_out_other_sessions(client, factory, default_password):
    user = (await factory.teacher()).user
    here = await _signed_in(client, user, default_password)
    elsewhere = await _signed_in(client, user, default_password)

    wrong = await client.post("/api/auth/change-password", headers=here,
                              json={"current_password": "not-it", "new_password": NEW})
    assert wrong.status_code == 400
    res = await client.post("/api/auth/change-password", headers=here,
                            json={"current_password": default_password, "new_password": NEW})
    assert res.status_code == 200, res.text

    assert await _status(client, here) == 200
    assert await _status(client, elsewhere) == 401
    assert (await _login(client, user, default_password)).status_code == 401
    assert (await _login(client, user, NEW)).status_code == 200


async def test_reset_link_is_stored_hashed_shown_once_and_ends_every_session(
        client, db, factory, auth_headers, default_password):
    admin, user = await factory.admin(), (await factory.student()).user
    stolen = await _signed_in(client, user, default_password)
    token = await _reset_link(client, auth_headers(admin), user)

    stored = (await db.execute(text("SELECT token FROM password_reset_tokens WHERE user_id = :u"), {"u": user.id})).scalars().all()
    assert stored == [auth_sessions.hash_reset_token(token)]
    listed = (await client.get("/api/auth/admin/reset-requests", headers=auth_headers(admin))).json()["requests"]
    assert [r["token"] for r in listed if r["email"] == user.email] == [None]

    body = {"token": token, "new_password": NEW}
    assert (await client.post("/api/auth/reset-password", json=body)).status_code == 200
    assert (await client.post("/api/auth/reset-password", json=body)).status_code == 400
    assert await _status(client, stolen) == 401
    assert (await _login(client, user, NEW)).status_code == 200


async def test_forgot_password_cannot_cancel_a_link_the_admin_sent(client, factory, auth_headers):
    admin, user = await factory.admin(), (await factory.student()).user
    token = await _reset_link(client, auth_headers(admin), user)
    assert (await client.post("/api/auth/forgot-password", json={"email": user.email})).status_code == 200
    res = await client.post("/api/auth/reset-password", json={"token": token, "new_password": NEW})
    assert res.status_code == 200, res.text


async def test_forgot_password_puts_the_user_on_the_admin_list_once(client, factory, auth_headers):
    admin, user = await factory.admin(), (await factory.student()).user
    for _ in range(2):
        assert (await client.post("/api/auth/forgot-password", json={"email": user.email.upper()})).status_code == 200
    listed = (await client.get("/api/auth/admin/reset-requests", headers=auth_headers(admin))).json()["requests"]
    assert len([r for r in listed if r["email"] == user.email]) == 1


async def test_purge_keeps_live_rows(db, factory):
    user = (await factory.student()).user
    live = await auth_sessions.start_session(db, user)
    old = await auth_sessions.start_session(db, user)
    await auth_sessions.record_login_failure(db, "new@example.com", "198.51.100.1")
    await db.execute(text("UPDATE user_sessions SET revoked_at = :t WHERE id = :i"),
                     {"t": auth_sessions.utc_now() - timedelta(days=2), "i": old})
    await db.execute(text("INSERT INTO login_failures (email, ip_address, created_at) VALUES ('old@example.com', '198.51.100.1', :t)"),
                     {"t": auth_sessions.utc_now() - timedelta(hours=1)})
    await auth_sessions.purge_expired(db)
    assert (await db.execute(text("SELECT id FROM user_sessions"))).scalars().all() == [live]
    assert (await db.execute(text("SELECT email FROM login_failures"))).scalars().all() == ["new@example.com"]


def test_sql_logging_and_debug_are_off_by_default_and_parameters_hidden():
    from app.core.config import Settings
    from app.core.database import async_engine, sync_engine

    assert Settings.model_fields["debug"].default is False
    assert Settings.model_fields["sql_echo"].default is False
    assert async_engine.sync_engine.hide_parameters and sync_engine.hide_parameters
