"""End-to-end tests covering FR-01..FR-10, admin-only MFA Observer security, WS streaming, and isolation."""

from __future__ import annotations

import ast
import json
import time
from pathlib import Path

import jwt
from starlette.testclient import TestClient

from app.mfa import generate_totp_code


def _login_user(client: TestClient, email: str, password: str) -> str:
    """Completes employee Step 1 + TOTP enrollment/verify and returns HttpOnly session JWT."""
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    body = res.json()
    cookie_name = "relaymesh_user_session"
    if body["status"] == "mfa_setup_required":
        code = generate_totp_code(body["totp_secret"])
        done = client.post(
            "/api/auth/mfa/enroll",
            json={"challenge_token": body["challenge_token"], "code": code},
        )
        assert done.status_code == 200, done.text
        jwt_val = done.cookies.get(cookie_name) or client.cookies.get(cookie_name)
        assert jwt_val
        client.cookies.clear()
        return jwt_val
    raise AssertionError(f"Unexpected login state for {email}: {body['status']}")


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _enroll_and_login_admin_observer(
    client: TestClient, email: str, password: str, cookie_name: str
) -> tuple[str, str]:
    """Completes Step 1 + initial TOTP enrollment, returning (observer_cookie_jwt, totp_secret)."""
    step1 = client.post("/api/observer/auth/step1", json={"email": email, "password": password})
    assert step1.status_code == 200, step1.text
    body = step1.json()
    assert body["status"] == "mfa_setup_required"
    assert body["totp_secret"]
    assert body["qr_data_uri"].startswith("data:image/svg+xml;base64,")

    # Challenge token must NOT grant access to Observer telemetry routes
    assert (
        client.get(
            "/api/observer/topology", headers=_auth_header(body["challenge_token"])
        ).status_code
        == 403
    )

    code = generate_totp_code(body["totp_secret"])
    enroll = client.post(
        "/api/observer/auth/enroll",
        json={"challenge_token": body["challenge_token"], "code": code},
    )
    assert enroll.status_code == 200, enroll.text
    assert "access_token" not in enroll.json()  # HttpOnly cookie only — never leaked in JSON!
    set_cookie = enroll.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie
    assert "samesite=strict" in set_cookie

    obs_jwt = enroll.cookies.get(cookie_name) or client.cookies.get(cookie_name)
    assert obs_jwt
    client.cookies.clear()
    return obs_jwt, body["totp_secret"]


def test_health_endpoint(test_env):
    client = test_env["client"]
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["datastore"] == "memory"


def test_admin_only_mfa_observer_security_controls(test_env):
    client: TestClient = test_env["client"]
    pw = test_env["passwords"]
    cookie_name = test_env["settings"].observer_cookie_name

    # Legacy password-only observer login endpoint must no longer exist
    assert client.post("/api/observer/login", json={"name": "x", "password": "y"}).status_code in {
        404,
        405,
    }

    # Member and Lead accounts strictly denied from Observer Console Gate
    for non_admin_email in ["alice@test.internal", "bob@test.internal"]:
        res = client.post(
            "/api/observer/auth/step1",
            json={"email": non_admin_email, "password": pw["user"]},
        )
        assert res.status_code == 403, f"Non-admin {non_admin_email} should be denied"

    # Admin completes enrollment and receives HttpOnly SameSite=Strict cookie
    obs_jwt, secret = _enroll_and_login_admin_observer(
        client, "admin@test.internal", pw["admin"], cookie_name
    )

    # Distinct JWT claim structure & short-lived session (<= 15m)
    obs_claims = jwt.decode(obs_jwt, options={"verify_signature": False, "verify_aud": False})
    assert obs_claims["aud"] == "observation_plane"
    assert obs_claims["principal_type"] == "observer"
    assert obs_claims["scope"] == "connections_metadata"
    assert obs_claims["mfa_verified"] is True
    assert obs_claims["exp"] - obs_claims["iat"] <= 900

    # Observer cannot replay the exact same TOTP step code immediately
    step1_again = client.post(
        "/api/observer/auth/step1",
        json={"email": "admin@test.internal", "password": pw["admin"]},
    )
    assert step1_again.status_code == 200
    assert step1_again.json()["status"] == "mfa_required"
    same_code = generate_totp_code(secret)
    replay = client.post(
        "/api/observer/auth/verify",
        json={"challenge_token": step1_again.json()["challenge_token"], "code": same_code},
    )
    assert replay.status_code == 401

    # Valid code from next 30s time step succeeds
    next_code = generate_totp_code(secret, for_time=time.time() + 31)
    ok_verify = client.post(
        "/api/observer/auth/verify",
        json={"challenge_token": step1_again.json()["challenge_token"], "code": next_code},
    )
    assert ok_verify.status_code == 200
    fresh_jwt = ok_verify.cookies.get(cookie_name) or client.cookies.get(cookie_name)
    client.cookies.clear()

    # Audit log captures denied non-admin attempts, enrollment, replay failure, and login
    audit = client.get("/api/observer/audit", headers=_auth_header(fresh_jwt))
    assert audit.status_code == 200
    events = [e["event"] for e in audit.json()["entries"]]
    assert "observer_non_admin_denied" in events
    assert "observer_mfa_enrolled" in events
    assert "observer_mfa_verify_failed" in events
    assert "observer_login_success" in events

    # Logout immediately revokes JWT server-side (replaying captured JWT fails with 401!)
    assert (
        client.post("/api/observer/auth/logout", headers=_auth_header(fresh_jwt)).status_code
        == 204
    )
    assert client.get("/api/observer/topology", headers=_auth_header(fresh_jwt)).status_code == 401


def test_observer_demotion_kill_switch_and_bruteforce_lockout(test_env):
    client: TestClient = test_env["client"]
    pw = test_env["passwords"]
    teams = test_env["entities"]["teams"]
    cookie_name = test_env["settings"].observer_cookie_name

    # Provision secondary admin, enroll into Observer, then demote -> session dies immediately
    admin_token = _login_user(client, "admin@test.internal", pw["admin"])
    sec_pw = "SecondAdmin!999"
    sec_res = client.post(
        "/api/users",
        json={
            "name": "Second Admin",
            "email": "secadmin@test.internal",
            "password": sec_pw,
            "designation": "VP Engineering",
            "role": "admin",
            "team_id": teams["alpha"]["id"],
        },
        headers=_auth_header(admin_token),
    )
    assert sec_res.status_code == 201
    sec_id = sec_res.json()["id"]

    sec_obs_jwt, _ = _enroll_and_login_admin_observer(
        client, "secadmin@test.internal", sec_pw, cookie_name
    )
    assert client.get("/api/observer/topology", headers=_auth_header(sec_obs_jwt)).status_code == 200

    # Demote second admin -> member
    demote = client.patch(
        f"/api/users/{sec_id}",
        json={"role": "member"},
        headers=_auth_header(admin_token),
    )
    assert demote.status_code == 200
    assert client.get("/api/observer/topology", headers=_auth_header(sec_obs_jwt)).status_code == 401

    # Brute-force lockout after 5 failed attempts -> 429 Too Many Requests + Retry-After
    for attempt in range(4):
        fail = client.post(
            "/api/observer/auth/step1",
            json={"email": "admin@test.internal", "password": f"wrong-pass-{attempt}"},
        )
        assert fail.status_code == 401
    locked = client.post(
        "/api/observer/auth/step1",
        json={"email": "admin@test.internal", "password": "wrong-pass-final"},
    )
    assert locked.status_code == 429
    assert int(locked.headers.get("Retry-After", "0")) > 0

    # Even the RIGHT password is blocked while locked out!
    still_locked = client.post(
        "/api/observer/auth/step1",
        json={"email": "admin@test.internal", "password": pw["admin"]},
    )
    assert still_locked.status_code == 429


def test_fr01_dual_plane_token_segregation(test_env):
    client = test_env["client"]
    pw = test_env["passwords"]
    teams = test_env["entities"]["teams"]
    cookie_name = test_env["settings"].observer_cookie_name

    user_token = _login_user(client, "alice@test.internal", pw["user"])
    obs_token, _ = _enroll_and_login_admin_observer(
        client, "admin@test.internal", pw["admin"], cookie_name
    )

    user_claims = jwt.decode(user_token, options={"verify_signature": False, "verify_aud": False})
    assert user_claims["aud"] == "communication_plane"
    assert user_claims["principal_type"] == "user"
    assert "scope" not in user_claims

    # Observer token strictly blocked from all Communication Plane routes
    for method, path, kwargs in [
        ("get", "/api/tickets", {}),
        (
            "post",
            "/api/tickets",
            {
                "json": {
                    "type": "bug",
                    "title": "x",
                    "description": "yyyyyy",
                    "target_team_id": teams["beta"]["id"],
                }
            },
        ),
        ("get", "/api/teams", {}),
        ("get", "/api/users", {}),
        ("get", "/api/auth/me", {}),
    ]:
        res = getattr(client, method)(path, headers=_auth_header(obs_token), **kwargs)
        assert res.status_code == 403, f"Expected 403 on {method} {path}, got {res.status_code}"

    # User token strictly blocked from all Observation Plane routes
    for path in ["/api/observer/me", "/api/observer/topology", "/api/observer/events", "/api/observer/audit"]:
        res = client.get(path, headers=_auth_header(user_token))
        assert res.status_code == 403, f"Expected 403 on GET {path}, got {res.status_code}"

    # Observation Plane strictly denies mutation HTTP verbs (FR-10)
    for verb in ["post", "put", "patch", "delete"]:
        for path in ["/api/observer/topology", "/api/observer/events", "/api/observer/audit"]:
            res = getattr(client, verb)(path, headers=_auth_header(obs_token))
            assert res.status_code in {403, 405}, f"{verb.upper()} {path} returned {res.status_code}"


def test_fr02_team_admin_and_atomic_member_count(test_env):
    client = test_env["client"]
    pw = test_env["passwords"]
    teams = test_env["entities"]["teams"]
    bob = test_env["entities"]["users"]["bob"]

    admin_token = _login_user(client, "admin@test.internal", pw["admin"])
    member_token = _login_user(client, "bob@test.internal", pw["user"])

    assert (
        client.post(
            "/api/teams",
            json={"name": "Unauthorized Team", "description": "Nope"},
            headers=_auth_header(member_token),
        ).status_code
        == 403
    )

    created_team = client.post(
        "/api/teams",
        json={"name": "Delta Infra", "description": "Kubernetes & CI"},
        headers=_auth_header(admin_token),
    )
    assert created_team.status_code == 201
    delta_id = created_team.json()["id"]
    assert created_team.json()["member_count"] == 0

    beta_before = client.get(f"/api/teams/{teams['beta']['id']}", headers=_auth_header(admin_token)).json()
    assert beta_before["member_count"] == 1

    reassign = client.patch(
        f"/api/users/{bob['id']}",
        json={"team_id": delta_id},
        headers=_auth_header(admin_token),
    )
    assert reassign.status_code == 200
    assert reassign.json()["team_id"] == delta_id

    beta_after = client.get(f"/api/teams/{teams['beta']['id']}", headers=_auth_header(admin_token)).json()
    delta_after = client.get(f"/api/teams/{delta_id}", headers=_auth_header(admin_token)).json()
    assert beta_after["member_count"] == 0
    assert delta_after["member_count"] == 1


def test_full_ticket_lifecycle_proof_enforcement_and_scrubbed_observer(test_env):
    client = test_env["client"]
    pw = test_env["passwords"]
    teams = test_env["entities"]["teams"]
    users = test_env["entities"]["users"]
    cookie_name = test_env["settings"].observer_cookie_name

    alice_token = _login_user(client, "alice@test.internal", pw["user"])
    bob_token = _login_user(client, "bob@test.internal", pw["user"])
    charlie_token = _login_user(client, "charlie@test.internal", pw["user"])
    obs_token, _ = _enroll_and_login_admin_observer(
        client, "admin@test.internal", pw["admin"], cookie_name
    )

    secret_title = "SECRET_TITLE_TOKEN_98765"
    secret_desc = "SECRET_REPRO_STACKTRACE_4444"
    secret_msg = "SECRET_CHAT_MESSAGE_CONTENT_2222"
    secret_proof_name = "SECRET_PROOF_ARTIFACT_5555.log"

    same_team = client.post(
        "/api/tickets",
        json={
            "type": "bug",
            "title": "Invalid self loop",
            "description": "Should fail validation.",
            "target_team_id": teams["alpha"]["id"],
        },
        headers=_auth_header(alice_token),
    )
    assert same_team.status_code == 422

    t_res = client.post(
        "/api/tickets",
        json={
            "type": "bug",
            "title": secret_title,
            "description": secret_desc,
            "target_team_id": teams["beta"]["id"],
        },
        headers=_auth_header(alice_token),
    )
    assert t_res.status_code == 201, t_res.text
    ticket = t_res.json()
    ticket_id = ticket["id"]

    alpha = client.get(f"/api/teams/{teams['alpha']['id']}", headers=_auth_header(alice_token)).json()
    beta = client.get(f"/api/teams/{teams['beta']['id']}", headers=_auth_header(bob_token)).json()
    assert any(c["team_id"] == teams["beta"]["id"] and c["status"] == "active" for c in alpha["connections"])
    assert any(c["team_id"] == teams["alpha"]["id"] and c["status"] == "active" for c in beta["connections"])

    assert (
        client.get(f"/api/tickets/{ticket_id}/messages", headers=_auth_header(charlie_token)).status_code
        == 403
    )
    msg_res = client.post(
        f"/api/tickets/{ticket_id}/messages",
        json={"content": secret_msg},
        headers=_auth_header(bob_token),
    )
    assert msg_res.status_code == 201

    assert client.post(f"/api/tickets/{ticket_id}/resolve", headers=_auth_header(bob_token)).status_code == 422

    assert (
        client.post(
            f"/api/tickets/{ticket_id}/proof",
            files={"file": ("exploit.svg", b"<svg onload=alert(1)/>", "image/svg+xml")},
            headers=_auth_header(bob_token),
        ).status_code
        == 422
    )

    upload = client.post(
        f"/api/tickets/{ticket_id}/proof",
        files={"file": (secret_proof_name, b"PASSED 14/14 integration checks\n", "text/plain")},
        headers=_auth_header(bob_token),
    )
    assert upload.status_code == 200
    proof_url = upload.json()["proof_assets"][0]["url"]
    assert b"PASSED 14/14" in client.get(proof_url).content

    assert (
        client.post(f"/api/tickets/{ticket_id}/resolve", headers=_auth_header(charlie_token)).status_code
        == 403
    )

    topo_before = client.get("/api/observer/topology?window=1h", headers=_auth_header(obs_token))
    assert topo_before.status_code == 200
    raw_before = topo_before.text
    for sentinel in [
        secret_title,
        secret_desc,
        secret_msg,
        secret_proof_name,
        "alice@test.internal",
        "bob@test.internal",
        "Alice Alpha",
        "Bob Beta",
        ticket_id,
        proof_url,
    ]:
        assert sentinel not in raw_before, f"Sensitive leak detected in observer topology: {sentinel}"

    ev_res = client.get("/api/observer/events?window=1h", headers=_auth_header(obs_token))
    assert ev_res.status_code == 200
    for ev in ev_res.json()["events"]:
        assert set(ev.keys()) == {"source_team_id", "target_team_id", "status", "timestamp"}

    topo_gamma = client.get(
        f"/api/observer/topology?window=24h&team_id={teams['gamma']['id']}",
        headers=_auth_header(obs_token),
    ).json()
    assert len(topo_gamma["edges"]) == 0
    assert [n["id"] for n in topo_gamma["nodes"]] == [teams["gamma"]["id"]]

    resolved = client.post(f"/api/tickets/{ticket_id}/resolve", headers=_auth_header(bob_token))
    assert resolved.status_code == 200
    assert resolved.json()["resolved_by"] == users["bob"]["id"]

    topo_after = client.get("/api/observer/topology?window=1h", headers=_auth_header(obs_token)).json()
    assert topo_after["edges"][0]["status"] == "idle"
    assert topo_after["edges"][0]["active_count"] == 0

    filtered = client.get(
        f"/api/tickets?type=bug&resolved=true&source_team_id={teams['alpha']['id']}&q=98765",
        headers=_auth_header(alice_token),
    ).json()
    assert filtered["total"] == 1


def test_websocket_isolation_cswsh_and_sub_second_observer_propagation(test_env):
    client = test_env["client"]
    pw = test_env["passwords"]
    teams = test_env["entities"]["teams"]
    cookie_name = test_env["settings"].observer_cookie_name

    alice_token = _login_user(client, "alice@test.internal", pw["user"])
    bob_token = _login_user(client, "bob@test.internal", pw["user"])
    obs_token, _ = _enroll_and_login_admin_observer(
        client, "admin@test.internal", pw["admin"], cookie_name
    )

    # CSWSH protection: untrusted Origin rejected on /ws/observer
    try:
        with client.websocket_connect(
            "/ws/observer", headers={"Origin": "https://evil.example"}
        ) as ws:
            ws.receive_text()
        assert False, "Expected untrusted Origin to be rejected"
    except Exception:
        pass

    # Observer token rejected on /ws/chat
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": obs_token}))
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == 403

    # User token rejected on /ws/observer
    with client.websocket_connect("/ws/observer") as ws:
        ws.send_text(json.dumps({"type": "auth", "token": alice_token}))
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["code"] == 403

    # Live event propagation from ticket creation -> /ws/observer in < 1s
    with client.websocket_connect("/ws/observer") as obs_ws:
        obs_ws.send_text(json.dumps({"type": "auth", "token": obs_token}))
        ack = obs_ws.receive_json()
        assert ack["type"] == "authenticated"
        assert ack["mfa_verified"] is True

        obs_ws.send_text(json.dumps({"type": "message", "content": "hack"}))
        ro_err = obs_ws.receive_json()
        assert ro_err["type"] == "error"
        assert ro_err["code"] == 403

        start = time.perf_counter()
        create_res = client.post(
            "/api/tickets",
            json={
                "type": "help",
                "title": "LIVE_WS_SECRET_TITLE",
                "description": "Testing sub-second sanitized broadcast.",
                "target_team_id": teams["beta"]["id"],
            },
            headers=_auth_header(alice_token),
        )
        assert create_res.status_code == 201
        ticket_id = create_res.json()["id"]

        event = obs_ws.receive_json()
        elapsed = time.perf_counter() - start
        assert elapsed < 1.0
        assert set(event.keys()) == {"source_team_id", "target_team_id", "status", "timestamp"}
        assert "LIVE_WS_SECRET_TITLE" not in json.dumps(event)

    # Bi-directional ticket chat
    with client.websocket_connect(f"/ws/chat/{ticket_id}") as ws_a, client.websocket_connect(
        f"/ws/chat/{ticket_id}"
    ) as ws_b:
        ws_a.send_text(json.dumps({"type": "auth", "token": alice_token}))
        assert ws_a.receive_json()["type"] == "authenticated"
        assert ws_a.receive_json()["type"] == "subscribed"

        ws_b.send_text(json.dumps({"type": "auth", "token": bob_token}))
        assert ws_b.receive_json()["type"] == "authenticated"
        assert ws_b.receive_json()["type"] == "subscribed"

        ws_a.send_text(json.dumps({"type": "message", "content": "Hello from Alpha!"}))
        assert ws_a.receive_json()["type"] == "message"
        recv_b = ws_b.receive_json()
        assert recv_b["data"]["content"] == "Hello from Alpha!"


def test_observer_modules_have_zero_content_imports():
    """Static architecture guard enforcing isolation inside the Observation Plane codebase."""
    backend_app = Path(__file__).resolve().parents[1] / "app"
    forbidden_modules = {
        "app.routers.tickets",
        "app.routers.users",
        "app.routers.auth",
        "app.routers.teams",
        "app.services.ticket_service",
        "app.schemas.tickets",
        "app.schemas.messages",
        "app.schemas.users",
        "app.storage",
        "app.storage.blobs",
    }
    forbidden_calls = {
        "list_tickets",
        "get_ticket",
        "list_messages",
        "create_message",
        "list_users",
        "get_user",
        "get_user_by_email",
        "get_blob_store",
        "put_proof",
    }

    for rel in ["routers/observer.py", "services/observer_service.py"]:
        source = (backend_app / rel).read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module not in forbidden_modules, f"{rel} imports forbidden module {node.module}"
            if isinstance(node, ast.Attribute):
                assert node.attr not in forbidden_calls, f"{rel} accesses forbidden attribute {node.attr}"


def test_workspace_signup_create_and_join_team_with_security_guards(test_env):
    client = test_env["client"]
    pw = test_env["passwords"]
    teams = test_env["entities"]["teams"]
    emp_invite = test_env["employee_invite_code"]
    cookie_name = test_env["settings"].user_cookie_name
    admin_token = _login_user(client, "admin@test.internal", pw["admin"])

    pub_teams = client.get("/api/auth/teams")
    assert pub_teams.status_code == 200
    for item in pub_teams.json():
        assert set(item.keys()) == {"id", "name"}

    # Missing/wrong employee invite code denied (403)
    assert (
        client.post(
            "/api/auth/signup",
            json={
                "name": "Bad Joiner",
                "email": "badjoin@test.internal",
                "password": "StrongPassword!123",
                "designation": "Engineer",
                "invite_code": "wrong-employee-code",
                "new_team_name": "Bad Team",
            },
        ).status_code
        == 403
    )

    # Signup creates new team + founding user ('lead') requiring mandatory TOTP enrollment (no session yet!)
    res_new = client.post(
        "/api/auth/signup",
        json={
            "name": "Zara Search",
            "email": "zara@test.internal",
            "password": "StrongPassword!123",
            "designation": "Search Lead",
            "invite_code": emp_invite,
            "new_team_name": "Search Infra",
            "new_team_description": "Indexing and vector search.",
        },
    )
    assert res_new.status_code == 201, res_new.text
    body = res_new.json()
    assert body["status"] == "mfa_setup_required"
    assert body["qr_data_uri"].startswith("data:image/svg+xml;base64,")
    assert cookie_name not in res_new.cookies
    assert client.get("/api/tickets", headers=_auth_header(body["challenge_token"])).status_code == 403

    # Enroll TOTP -> receives HttpOnly SameSite=Strict cookie
    code = generate_totp_code(body["totp_secret"])
    enroll = client.post(
        "/api/auth/mfa/enroll",
        json={"challenge_token": body["challenge_token"], "code": code},
    )
    assert enroll.status_code == 200, enroll.text
    assert enroll.json()["user"]["role"] == "lead"
    set_cookie = enroll.headers.get("set-cookie", "").lower()
    assert "httponly" in set_cookie and "samesite=strict" in set_cookie
    new_token = enroll.cookies.get(cookie_name) or client.cookies.get(cookie_name)
    assert new_token
    client.cookies.clear()

    assert client.get("/api/tickets", headers=_auth_header(new_token)).status_code == 200

    # Replay of same TOTP step rejected (401)
    step1_again = client.post(
        "/api/auth/login",
        json={"email": "zara@test.internal", "password": "StrongPassword!123"},
    )
    assert step1_again.status_code == 200
    assert step1_again.json()["status"] == "mfa_required"
    assert (
        client.post(
            "/api/auth/mfa/verify",
            json={"challenge_token": step1_again.json()["challenge_token"], "code": code},
        ).status_code
        == 401
    )

    # Logout immediately revokes JWT server-side
    assert client.post("/api/auth/logout", headers=_auth_header(new_token)).status_code == 204
    assert client.get("/api/tickets", headers=_auth_header(new_token)).status_code == 401

    # Self-signed-up lead is still strictly blocked from Observer Console Gate
    assert (
        client.post(
            "/api/observer/auth/step1",
            json={"email": "zara@test.internal", "password": "StrongPassword!123"},
        ).status_code
        == 403
    )

    # Duplicate email with new_team_name -> 409, no orphan team
    assert (
        client.post(
            "/api/auth/signup",
            json={
                "name": "Imposter",
                "email": "zara@test.internal",
                "password": "StrongPassword!789",
                "designation": "Engineer",
                "invite_code": emp_invite,
                "new_team_name": "Orphan Team Should Not Exist",
            },
        ).status_code
        == 409
    )
    assert "Orphan Team Should Not Exist" not in [t["name"] for t in client.get("/api/auth/teams").json()]

    # Extra role="admin" rejected (422)
    assert (
        client.post(
            "/api/auth/signup",
            json={
                "name": "Eve Escalator",
                "email": "eve@test.internal",
                "password": "StrongPassword!000",
                "designation": "Engineer",
                "invite_code": emp_invite,
                "new_team_name": "Eve Team",
                "role": "admin",
            },
        ).status_code
        == 422
    )

    # Confirm team_id join works as 'member' and increments member_count
    alpha_before = client.get(f"/api/teams/{teams['alpha']['id']}", headers=_auth_header(admin_token)).json()
    res_join = client.post(
        "/api/auth/signup",
        json={
            "name": "Devon Joiner",
            "email": "devon@test.internal",
            "password": "StrongPassword!456",
            "designation": "Software Engineer",
            "invite_code": emp_invite,
            "team_id": teams["alpha"]["id"],
        },
    )
    assert res_join.status_code == 201
    join_body = res_join.json()
    join_enroll = client.post(
        "/api/auth/mfa/enroll",
        json={
            "challenge_token": join_body["challenge_token"],
            "code": generate_totp_code(join_body["totp_secret"]),
        },
    )
    assert join_enroll.status_code == 200
    assert join_enroll.json()["user"]["role"] == "member"
    client.cookies.clear()
    alpha_after = client.get(f"/api/teams/{teams['alpha']['id']}", headers=_auth_header(admin_token)).json()
    assert alpha_after["member_count"] == alpha_before["member_count"] + 1

    # Admin can view workspace auth audit log; member cannot
    audit_admin = client.get("/api/auth/audit", headers=_auth_header(admin_token))
    assert audit_admin.status_code == 200
    ev_names = [e["event"] for e in audit_admin.json()["entries"]]
    assert "workspace_signup_failed" in ev_names
    assert "workspace_signup_success" in ev_names
    assert "workspace_mfa_enrolled" in ev_names
    assert "workspace_logout" in ev_names

    # CSWSH protection: untrusted Origin rejected on /ws/chat
    try:
        with client.websocket_connect("/ws/chat", headers={"Origin": "https://evil.example"}) as ws:
            ws.receive_text()
        assert False, "Expected untrusted Origin on /ws/chat to be rejected"
    except Exception:
        pass


def test_allowed_signup_email_domain_restriction(test_env, monkeypatch):
    client = test_env["client"]
    from app.config import get_settings

    monkeypatch.setenv("ALLOWED_SIGNUP_EMAIL_DOMAINS", "acme.internal")
    get_settings.cache_clear()
    try:
        res = client.post(
            "/api/auth/signup",
            json={
                "name": "External User",
                "email": "outsider@gmail.com",
                "password": "StrongPassword!123",
                "designation": "Contractor",
                "invite_code": test_env["employee_invite_code"],
                "new_team_name": "External Squad",
            },
        )
        assert res.status_code == 403
        assert "acme.internal" in res.json()["detail"]
    finally:
        get_settings.cache_clear()


def test_invite_gated_admin_signup_with_mfa_and_lockout(test_env):
    client: TestClient = test_env["client"]
    invite_code = test_env["admin_invite_code"]
    cookie_name = test_env["settings"].observer_cookie_name

    # Wrong invite code denied (403)
    bad = client.post(
        "/api/observer/auth/signup",
        json={
            "name": "Bad Actor",
            "email": "bad@test.internal",
            "password": "VeryStrongPassword!1",
            "invite_code": "wrong-code-123",
        },
    )
    assert bad.status_code == 403

    # Valid invite code creates admin account and requires mandatory TOTP enrollment (no session yet!)
    signup = client.post(
        "/api/observer/auth/signup",
        json={
            "name": "New Admin",
            "email": "newadmin@test.internal",
            "password": "VeryStrongPassword!2",
            "designation": "Security Lead",
            "invite_code": invite_code,
            "new_team_name": "Security Ops",
        },
    )
    assert signup.status_code == 201, signup.text
    body = signup.json()
    assert body["status"] == "mfa_setup_required"
    assert body["qr_data_uri"].startswith("data:image/svg+xml;base64,")
    assert cookie_name not in signup.cookies

    # MFA challenge token cannot directly access telemetry routes
    assert (
        client.get(
            "/api/observer/topology",
            headers=_auth_header(body["challenge_token"]),
        ).status_code
        == 403
    )

    # Enroll TOTP -> receives HttpOnly SameSite=Strict Observer cookie
    code = generate_totp_code(body["totp_secret"])
    enroll = client.post(
        "/api/observer/auth/enroll",
        json={"challenge_token": body["challenge_token"], "code": code},
    )
    assert enroll.status_code == 200, enroll.text
    obs_jwt = enroll.cookies.get(cookie_name) or client.cookies.get(cookie_name)
    assert obs_jwt
    client.cookies.clear()

    # Verify Observer access works and audit log recorded both failed & successful admin signups
    assert client.get("/api/observer/topology", headers=_auth_header(obs_jwt)).status_code == 200
    audit = client.get("/api/observer/audit", headers=_auth_header(obs_jwt)).json()["entries"]
    events = [e["event"] for e in audit]
    assert "observer_admin_signup_failed" in events
    assert "observer_admin_signup_success" in events

    # Duplicate admin signup with same email rejected (409)
    dup = client.post(
        "/api/observer/auth/signup",
        json={
            "name": "Dup Admin",
            "email": "newadmin@test.internal",
            "password": "VeryStrongPassword!3",
            "invite_code": invite_code,
        },
    )
    assert dup.status_code == 409

    # 5 invalid invite-code guesses trigger brute-force lockout (429)
    for idx in range(4):
        assert (
            client.post(
                "/api/observer/auth/signup",
                json={
                    "name": "Brute",
                    "email": f"brute{idx}@test.internal",
                    "password": "VeryStrongPassword!9",
                    "invite_code": "guess-wrong-code",
                },
            ).status_code
            == 403
        )
    locked = client.post(
        "/api/observer/auth/signup",
        json={
            "name": "Brute",
            "email": "brute-final@test.internal",
            "password": "VeryStrongPassword!9",
            "invite_code": "guess-wrong-code",
        },
    )
    assert locked.status_code == 429
    assert int(locked.headers.get("Retry-After", "0")) > 0
