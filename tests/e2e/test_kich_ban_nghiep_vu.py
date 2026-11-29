"""Auto-test suite mapped 1-to-1 from kichbantest.txt (TC-AUTH-01 .. TC-LOG-01)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

import app.jobs.warranty_job as warranty_job_mod
from app.modules.devices.models import StockItem
from app.modules.requests.models import Request
from tests.conftest import assert_handover_assignment_invariants, login_headers

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"


# ---------------------------------------------------------------------------
# PHAN 1: AUTH
# ---------------------------------------------------------------------------


@pytest.mark.tc("TC-AUTH-01")
def test_tc_auth_01_health_check(client: TestClient):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"success": True, "data": {"status": "healthy", "database": "ok"}}
    assert r.headers.get("X-Request-ID")


@pytest.mark.tc("TC-AUTH-02")
def test_tc_auth_02_admin_login_refresh_rotation_and_logout(client: TestClient):
    r_login = client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "Admin@123456"}
    )
    assert r_login.status_code == 200
    pair = r_login.json()["data"]
    assert pair["must_change_password"] is False
    access_1 = pair["access_token"]
    refresh_1 = pair["refresh_token"]

    hdrs_1 = {"Authorization": f"Bearer {access_1}"}
    r_me = client.get("/api/v1/auth/me", headers=hdrs_1)
    assert r_me.status_code == 200
    assert r_me.json()["data"]["role"] == "ADMIN"

    # Refresh token rotation
    r_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert r_ref.status_code == 200
    assert r_ref.json()["data"]["refresh_token"] != refresh_1

    # Old refresh token cannot be reused
    r_ref_old = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert r_ref_old.status_code == 401
    assert r_ref_old.json()["error"]["code"] == "TOKEN_REVOKED"

    # Logout all_sessions=true revokes access_token via token_version
    r_out = client.post("/api/v1/auth/logout", headers=hdrs_1, json={"all_sessions": True})
    assert r_out.status_code == 200
    r_after = client.get("/api/v1/auth/me", headers=hdrs_1)
    assert r_after.status_code == 401
    assert r_after.json()["error"]["code"] == "TOKEN_REVOKED"


@pytest.mark.tc("TC-AUTH-03")
def test_tc_auth_03_new_user_must_change_password_first(client: TestClient):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    r_create = client.post(
        "/api/v1/users",
        headers=admin_hdrs,
        json={
            "username": "user_a",
            "email": "user_a@example.com",
            "full_name": "User A",
            "role": "USER",
        },
    )
    assert r_create.status_code == 201
    assert r_create.json()["data"]["temp_password"] == "User@123456"

    hdrs_temp = login_headers(client, "user_a", "User@123456")
    r_blocked_dev = client.get("/api/v1/devices", headers=hdrs_temp)
    assert r_blocked_dev.status_code == 403
    assert r_blocked_dev.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

    r_blocked_prof = client.patch(
        "/api/v1/users/me", headers=hdrs_temp, json={"full_name": "Blocked", "version": 1}
    )
    assert r_blocked_prof.status_code == 403
    assert r_blocked_prof.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

    # Change password
    r_cp = client.post(
        "/api/v1/auth/change-password",
        headers=hdrs_temp,
        json={"current_password": "User@123456", "new_password": "MatKhauMoi@123"},
    )
    assert r_cp.status_code == 200

    # Re-login and update profile
    hdrs_new = login_headers(client, "user_a", "MatKhauMoi@123")
    assert client.get("/api/v1/devices", headers=hdrs_new).status_code == 200
    r_upd = client.patch(
        "/api/v1/users/me",
        headers=hdrs_new,
        json={"full_name": "User A Updated", "version": 1},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["data"]["version"] == 2


@pytest.mark.tc("TC-AUTH-04")
def test_tc_auth_04_locked_account_cannot_use_old_token_or_login(
    client: TestClient, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")

    # Admin locks Bob
    assert client.post(f"/api/v1/users/{seeded_data['bob_id']}/lock", headers=admin_hdrs).status_code == 200

    # Bob's existing token is rejected immediately
    r_old = client.get("/api/v1/devices", headers=bob_hdrs)
    assert r_old.status_code == 401
    assert r_old.json()["error"]["code"] == "ACCOUNT_INACTIVE"

    # Bob cannot login again
    r_login = client.post("/api/v1/auth/login", json={"username": "bob", "password": "User@123456"})
    assert r_login.status_code == 401
    assert r_login.json()["error"]["code"] == "ACCOUNT_INACTIVE"


@pytest.mark.tc("TC-AUTH-05")
def test_tc_auth_05_rate_limit_and_lockout_on_wrong_password(client: TestClient):
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"username": "alice", "password": "WrongPassword"})
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"

    r6 = client.post("/api/v1/auth/login", json={"username": "alice", "password": "WrongPassword"})
    assert r6.status_code == 429
    assert r6.json()["error"]["code"] == "RATE_LIMITED"
    assert r6.headers.get("Retry-After")


# ---------------------------------------------------------------------------
# PHAN 2: USERS
# ---------------------------------------------------------------------------


@pytest.mark.tc("TC-USER-01")
def test_tc_user_01_admin_crud_lock_unlock_reset_soft_delete(client: TestClient):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    created_ids: dict[str, str] = {}
    for code in ("A", "B", "C", "D", "E", "G"):
        r = client.post(
            "/api/v1/users",
            headers=admin_hdrs,
            json={
                "username": f"nv_{code.lower()}",
                "email": f"nv_{code.lower()}@example.com",
                "full_name": f"Nhan Vien {code}",
                "date_of_birth": "1997-05-10",
                "joined_at": "2024-03-01",
                "phone": "0901234567",
                "department": "IT",
                "role": "USER",
            },
        )
        assert r.status_code == 201
        created_ids[code] = r.json()["data"]["user"]["id"]

    # Lock & unlock C
    r_lock = client.post(f"/api/v1/users/{created_ids['C']}/lock", headers=admin_hdrs)
    assert r_lock.status_code == 200
    assert r_lock.json()["data"]["is_active"] is False

    r_unlock = client.post(f"/api/v1/users/{created_ids['C']}/unlock", headers=admin_hdrs)
    assert r_unlock.status_code == 200
    assert r_unlock.json()["data"]["is_active"] is True

    # Reset password D
    r_reset = client.post(f"/api/v1/users/{created_ids['D']}/reset-password", headers=admin_hdrs)
    assert r_reset.status_code == 200
    assert len(r_reset.json()["data"]["temp_password"]) >= 8

    # Soft delete E
    assert client.delete(f"/api/v1/users/{created_ids['E']}", headers=admin_hdrs).status_code == 200

    listed_usernames = {u["username"] for u in client.get("/api/v1/users", headers=admin_hdrs).json()["data"]}
    assert {"nv_a", "nv_b", "nv_c", "nv_d", "nv_g"}.issubset(listed_usernames)
    assert "nv_e" not in listed_usernames


@pytest.mark.tc("TC-USER-02")
def test_tc_user_02_recreate_after_soft_delete(client: TestClient):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    payload = {
        "username": "deleted_then_back",
        "email": "back@example.com",
        "full_name": "Come Back",
        "role": "USER",
    }
    uid1 = client.post("/api/v1/users", headers=admin_hdrs, json=payload).json()["data"]["user"]["id"]
    assert client.delete(f"/api/v1/users/{uid1}", headers=admin_hdrs).status_code == 200

    r2 = client.post("/api/v1/users", headers=admin_hdrs, json=payload)
    assert r2.status_code == 201
    assert r2.json()["data"]["user"]["id"] != uid1


@pytest.mark.tc("TC-USER-03")
def test_tc_user_03_admin_self_protection_and_rbac(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    admin_id = seeded_data["admin_id"]

    # Admin cannot self-lock, self-delete, or self-demote
    assert client.post(f"/api/v1/users/{admin_id}/lock", headers=admin_hdrs).status_code == 400
    assert client.delete(f"/api/v1/users/{admin_id}", headers=admin_hdrs).status_code == 400
    assert (
        client.patch(
            f"/api/v1/users/{admin_id}", headers=admin_hdrs, json={"role": "USER", "version": 1}
        ).status_code
        == 400
    )

    # Regular user blocked from Admin routes
    assert client.get("/api/v1/users", headers=alice_hdrs).status_code == 403
    assert (
        client.post(
            "/api/v1/devices",
            headers=alice_hdrs,
            json={"name": "Hack", "asset_tag": "H-1", "serial_number": "S-1"},
        ).status_code
        == 403
    )
    assert client.get("/api/v1/logs/audit", headers=alice_hdrs).status_code == 403

    # Optimistic lock conflict on stale version
    assert (
        client.patch(
            "/api/v1/users/me", headers=alice_hdrs, json={"full_name": "V1", "version": 1}
        ).status_code
        == 200
    )
    r_stale = client.patch(
        "/api/v1/users/me", headers=alice_hdrs, json={"full_name": "Stale", "version": 1}
    )
    assert r_stale.status_code == 409
    assert r_stale.json()["error"]["code"] == "OPTIMISTIC_LOCK_CONFLICT"


# ---------------------------------------------------------------------------
# PHAN 3: DEVICES
# ---------------------------------------------------------------------------


@pytest.mark.tc("TC-DEV-01")
def test_tc_dev_01_add_single_and_bulk_devices_without_model_id(client: TestClient):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    r_x = client.post(
        "/api/v1/devices",
        headers=admin_hdrs,
        json={"name": "MacBook Pro X", "asset_tag": "IT-X", "serial_number": "SN-X"},
    )
    assert r_x.status_code == 201
    assert r_x.json()["data"]["status"] == "IN_STOCK"

    r_z = client.post(
        "/api/v1/devices",
        headers=admin_hdrs,
        json={"name": "Monitor Z", "asset_tag": "IT-Z", "serial_number": "SN-Z", "quantity": 3},
    )
    assert r_z.status_code == 201
    assert len(r_z.json()["data"]) == 3

    r_unassigned = client.get("/api/v1/devices?unassigned_only=true", headers=admin_hdrs)
    assert r_unassigned.status_code == 200
    tags = {d["asset_tag"] for d in r_unassigned.json()["data"]}
    assert {"IT-X", "IT-Z-1", "IT-Z-2", "IT-Z-3"}.issubset(tags)
    assert all(d["current_holder_username"] is None for d in r_unassigned.json()["data"])


@pytest.mark.tc("TC-DEV-02")
def test_tc_dev_02_update_state_machine_soft_delete_and_user_visibility(
    client: TestClient, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")
    dev1 = seeded_data["dev1_id"]
    dev2 = seeded_data["dev2_id"]

    # Update device with optimistic lock
    r_upd = client.patch(
        f"/api/v1/devices/{dev1}",
        headers=admin_hdrs,
        json={"name": "Dell #1 Pro", "version": 1},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["data"]["version"] == 2

    assert (
        client.patch(
            f"/api/v1/devices/{dev1}",
            headers=admin_hdrs,
            json={"name": "Stale", "version": 1},
        ).status_code
        == 409
    )

    # Invalid transition IN_STOCK -> RETIRED
    r_bad_state = client.patch(
        f"/api/v1/devices/{dev1}/status",
        headers=admin_hdrs,
        json={"status": "RETIRED", "version": 2},
    )
    assert r_bad_state.status_code == 409
    assert r_bad_state.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

    # Assign dev1 to Alice, dev2 to Bob
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": dev1, "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": dev2, "assigned_to_user_id": seeded_data["bob_id"]},
        ).status_code
        == 201
    )

    # Cannot delete ASSIGNED device
    assert client.delete(f"/api/v1/devices/{dev1}", headers=admin_hdrs).status_code == 409

    # Valid transition ASSIGNED -> REPAIRING -> IN_STOCK -> soft delete
    assert (
        client.patch(
            f"/api/v1/devices/{dev1}/status",
            headers=admin_hdrs,
            json={"status": "REPAIRING", "version": 3},
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/devices/{dev1}/status",
            headers=admin_hdrs,
            json={"status": "IN_STOCK", "version": 4},
        ).status_code
        == 200
    )
    assert client.delete(f"/api/v1/devices/{dev1}", headers=admin_hdrs).status_code == 200

    # Bob only sees dev2 without purchase_price/supplier, and gets 404 for others
    r_bob_list = client.get("/api/v1/devices", headers=bob_hdrs)
    assert r_bob_list.status_code == 200
    assert len(r_bob_list.json()["data"]) == 1
    assert "purchase_price" not in r_bob_list.json()["data"][0]
    assert client.get(f"/api/v1/devices/{dev1}", headers=alice_hdrs).status_code == 404


# ---------------------------------------------------------------------------
# PHAN 4: ASSIGNMENTS & HANDOVERS
# ---------------------------------------------------------------------------


@pytest.mark.tc("TC-ASN-01")
@pytest.mark.tc("TC-ASN-02")
@pytest.mark.tc("TC-ASN-03")
@pytest.mark.tc("TC-ASN-04")
@pytest.mark.tc("TC-ASN-05")
def test_tc_asn_01_to_05_assign_transfer_dispute_loan_and_return(
    client: TestClient, test_session_factory, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")
    dev1 = seeded_data["dev1_id"]

    # TC-ASN-01: Assign dev1 to Alice; double-assign returns 409
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": dev1, "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    r_dup = client.post(
        "/api/v1/assignments",
        headers=admin_hdrs,
        json={"device_id": dev1, "assigned_to_user_id": seeded_data["bob_id"]},
    )
    assert r_dup.status_code == 409
    assert r_dup.json()["error"]["code"] == "DEVICE_ALREADY_ASSIGNED"

    # Two-way visibility (Device <-> Account)
    dev_info = client.get(f"/api/v1/devices/{dev1}", headers=admin_hdrs).json()["data"]
    assert dev_info["current_holder_username"] == "alice"
    alice_info = client.get(f"/api/v1/users/{seeded_data['alice_id']}", headers=admin_hdrs).json()["data"]
    assert alice_info["assigned_devices_count"] == 1

    # TC-ASN-02 & TC-ASN-03: Alice creates TRANSFER to Bob; wrong file rejected; Admin DISPUTES -> reverts to Alice
    assert (
        client.post(
            "/api/v1/handovers",
            headers=alice_hdrs,
            data={"device_id": dev1, "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
            files={"file": ("bad.exe", b"MZ\x90\x00", "application/octet-stream")},
        ).status_code
        == 415
    )

    r_tr1 = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": dev1, "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr1.png", PNG_BYTES, "image/png")},
    )
    assert r_tr1.status_code == 201
    assert r_tr1.json()["data"]["status"] == "PENDING_CONFIRM"
    tr1_id = r_tr1.json()["data"]["id"]

    # Admin rejects -> reverts to Alice
    r_disp = client.post(
        f"/api/v1/handovers/{tr1_id}/confirm",
        headers=admin_hdrs,
        json={"status": "DISPUTED", "note": "Thieu chu ky"},
    )
    assert r_disp.status_code == 200
    assert client.get(f"/api/v1/devices/{dev1}", headers=admin_hdrs).json()["data"]["current_holder_username"] == "alice"

    # TC-ASN-04: Alice creates LOAN to Bob -> auto-CONFIRMED immediately
    r_loan = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={
            "device_id": dev1,
            "to_user_id": seeded_data["bob_id"],
            "report_type": "LOAN",
            "note": "Muon tam",
        },
        files={"file": ("loan.pdf", PDF_BYTES, "application/pdf")},
    )
    assert r_loan.status_code == 201
    assert r_loan.json()["data"]["status"] == "CONFIRMED"
    assert client.get(f"/api/v1/devices/{dev1}", headers=bob_hdrs).status_code == 200

    # Full assignment trace has 4 entries (Admin->Alice, Alice->Bob, Admin->Alice revert, Alice->Bob loan)
    hist = client.get(f"/api/v1/assignments?device_id={dev1}", headers=admin_hdrs).json()["data"]
    assert len(hist) == 4
    active_assignment_id = hist[0]["id"]

    # TC-ASN-05: Admin returns device to IN_STOCK
    r_ret = client.post(
        f"/api/v1/assignments/{active_assignment_id}/return",
        headers=admin_hdrs,
        json={"target_status": "IN_STOCK"},
    )
    assert r_ret.status_code == 200
    assert r_ret.json()["data"]["returned_at"] is not None
    assert client.get(f"/api/v1/devices/{dev1}", headers=admin_hdrs).json()["data"]["status"] == "IN_STOCK"
    with test_session_factory() as db:
        assert_handover_assignment_invariants(db)


# ---------------------------------------------------------------------------
# PHAN 5: REQUESTS & CONCURRENCY
# ---------------------------------------------------------------------------


@pytest.mark.tc("TC-REQ-01")
def test_tc_req_01_approve_fulfill_reject_and_cancel(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    dell_id = seeded_data["model_dell_id"]

    # R1: Approve -> Fulfill
    r1_id = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "Need laptop R1", "items": [{"model_id": dell_id, "quantity_requested": 1}]},
    ).json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{r1_id}/approve", headers=admin_hdrs).status_code == 200
    r1_ful = client.post(f"/api/v1/requests/{r1_id}/fulfill", headers=admin_hdrs, json={})
    assert r1_ful.status_code == 200
    assert r1_ful.json()["data"]["status"] == "FULFILLED"

    # R2: Reject
    r2_id = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "Need laptop R2", "items": [{"model_id": dell_id, "quantity_requested": 1}]},
    ).json()["data"]["id"]
    r2_rej = client.post(
        f"/api/v1/requests/{r2_id}/reject",
        headers=admin_hdrs,
        json={"reject_reason": "Khong du ngan sach"},
    )
    assert r2_rej.status_code == 200
    assert r2_rej.json()["data"]["status"] == "REJECTED"

    # R3: User cancels while PENDING -> cannot approve afterwards
    r3_id = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "Need laptop R3", "items": [{"model_id": dell_id, "quantity_requested": 1}]},
    ).json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{r3_id}/cancel", headers=alice_hdrs).status_code == 200
    assert client.post(f"/api/v1/requests/{r3_id}/approve", headers=admin_hdrs).status_code == 409


@pytest.mark.tc("TC-REQ-04")
def test_tc_req_04_partially_fulfilled_multi_batch_and_admin_close(
    client: TestClient, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    dell_id = seeded_data["model_dell_id"]
    mouse_id = seeded_data["model_mouse_id"]

    # 1. Request 1 Laptop + 5 mice (stock has 3 mice) -> PARTIALLY_FULFILLED (4/6)
    req_id = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={
            "reason": "Need 1 laptop + 5 mice",
            "items": [
                {"model_id": dell_id, "quantity_requested": 1},
                {"model_id": mouse_id, "quantity_requested": 5},
            ],
        },
    ).json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{req_id}/approve", headers=admin_hdrs).status_code == 200

    r1 = client.post(f"/api/v1/requests/{req_id}/fulfill", headers=admin_hdrs, json={})
    assert r1.status_code == 200
    assert r1.json()["data"]["status"] == "PARTIALLY_FULFILLED"
    notifs = client.get("/api/v1/notifications", headers=alice_hdrs).json()["data"]
    assert any("4/6" in n["message"] for n in notifs)

    # 2. Restock 1 mouse -> PARTIALLY_FULFILLED -> PARTIALLY_FULFILLED (5/6)
    assert (
        client.post(
            f"/api/v1/device-models/{mouse_id}/stock/adjust",
            headers=admin_hdrs,
            json={"delta": 1, "version": 2, "reason": "Add 1"},
        ).status_code
        == 200
    )
    r2 = client.post(f"/api/v1/requests/{req_id}/fulfill", headers=admin_hdrs, json={})
    assert r2.status_code == 200
    assert r2.json()["data"]["status"] == "PARTIALLY_FULFILLED"

    # 3. Restock 1 more mouse -> FULFILLED (6/6) (stock version is now 4 after 2nd fulfill)
    assert (
        client.post(
            f"/api/v1/device-models/{mouse_id}/stock/adjust",
            headers=admin_hdrs,
            json={"delta": 1, "version": 4, "reason": "Add 1 more"},
        ).status_code
        == 200
    )
    r3 = client.post(f"/api/v1/requests/{req_id}/fulfill", headers=admin_hdrs, json={})
    assert r3.status_code == 200
    assert r3.json()["data"]["status"] == "FULFILLED"

    # 4. Admin closes remaining items of another PARTIALLY_FULFILLED request -> CLOSED (excluded from backlog)
    req2_id = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "Close partial", "items": [{"model_id": dell_id, "quantity_requested": 2}]},
    ).json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{req2_id}/approve", headers=admin_hdrs).status_code == 200
    assert client.post(f"/api/v1/requests/{req2_id}/fulfill", headers=admin_hdrs, json={}).json()["data"]["status"] == "PARTIALLY_FULFILLED"
    r_close = client.post(f"/api/v1/requests/{req2_id}/close", headers=admin_hdrs)
    assert r_close.status_code == 200
    assert r_close.json()["data"]["status"] == "CLOSED"
    assert r_close.json()["data"]["items"][0]["quantity_fulfilled"] == 1
    backlog_ids = {b["request_id"] for b in client.get("/api/v1/requests/backlog", headers=admin_hdrs).json()["data"]}
    assert req2_id not in backlog_ids


@pytest.mark.tc("TC-REQ-02")
def test_tc_req_02_20_users_race_3_mice_concurrency(
    client: TestClient, test_session_factory, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    mouse_id = seeded_data["model_mouse_id"]

    def _create(idx: int) -> str:
        r = client.post(
            "/api/v1/requests",
            headers=alice_hdrs,
            json={"reason": f"Mouse #{idx}", "items": [{"model_id": mouse_id, "quantity_requested": 1}]},
        )
        assert r.status_code == 201
        return r.json()["data"]["id"]

    with ThreadPoolExecutor(max_workers=20) as pool:
        req_ids = list(pool.map(_create, range(20)))

    for rid in req_ids:
        assert client.post(f"/api/v1/requests/{rid}/approve", headers=admin_hdrs).status_code == 200

    def _fulfill(rid: str) -> int:
        return client.post(f"/api/v1/requests/{rid}/fulfill", headers=admin_hdrs, json={}).status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(_fulfill, req_ids))

    assert statuses.count(200) == 3
    assert statuses.count(409) == 17

    with test_session_factory() as session:
        stock = session.scalar(select(StockItem).where(StockItem.model_id == mouse_id))
        assert stock is not None and stock.quantity == 0


# ---------------------------------------------------------------------------
# PHAN 6: NOTIFICATIONS, WARRANTY JOB & LOGS
# ---------------------------------------------------------------------------


@pytest.mark.tc("TC-NOTIF-01")
def test_tc_notif_01_warranty_job_dedup_and_mark_read(
    client: TestClient, test_session_factory, monkeypatch
):
    monkeypatch.setattr(warranty_job_mod, "SessionLocal", test_session_factory)
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")

    created_first = warranty_job_mod.check_expiring_warranties()
    created_second = warranty_job_mod.check_expiring_warranties()
    assert created_first >= 2
    assert created_second == 0  # Deduplicated

    unread = client.get("/api/v1/notifications/unread-count", headers=admin_hdrs).json()["data"]["unread_count"]
    assert unread >= 2
    assert client.post("/api/v1/notifications/read-all", headers=admin_hdrs).status_code == 200
    assert client.get("/api/v1/notifications/unread-count", headers=admin_hdrs).json()["data"]["unread_count"] == 0

    # Regular user does not receive Admin warranty alerts
    alice_notifs = client.get("/api/v1/notifications", headers=alice_hdrs).json()["data"]
    assert all(n["type"] != "WARRANTY_EXPIRY" for n in alice_notifs)


@pytest.mark.tc("TC-LOG-01")
def test_tc_log_01_admin_only_append_only_and_cursor_pagination(
    client: TestClient, test_session_factory, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")

    assert client.get("/api/v1/logs/audit", headers=alice_hdrs).status_code == 403
    assert client.get("/api/v1/logs/auth", headers=alice_hdrs).status_code == 403

    # Generate audit records
    for i in range(2):
        client.post(
            "/api/v1/requests",
            headers=alice_hdrs,
            json={"reason": f"Log test {i}", "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}]},
        )

    p1 = client.get("/api/v1/logs/audit?limit=1", headers=admin_hdrs).json()
    assert p1["meta"]["has_more"] is True
    p2 = client.get(f"/api/v1/logs/audit?limit=1&cursor={p1['meta']['next_cursor']}", headers=admin_hdrs).json()
    assert p1["data"][0]["id"] != p2["data"][0]["id"]

    with test_session_factory() as session:
        try:
            session.execute(text("UPDATE audit_logs SET action='TAMPER'"))
            assert False, "Expected SQLite trigger to block UPDATE"
        except Exception as exc:
            assert "append-only" in str(exc).lower()
            session.rollback()


@pytest.mark.tc("TC-DASH-01")
def test_tc_dash_01_directory_stock_ledger_overdue_loan_and_dashboard(
    client: TestClient, test_session_factory, seeded_data: dict, monkeypatch
):
    from datetime import timedelta
    from app.core.database import utc_now
    import app.jobs.maintenance_jobs as maint_mod

    monkeypatch.setattr(maint_mod, "SessionLocal", test_session_factory)
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")

    # 1. Directory
    r_dir = client.get("/api/v1/users/directory?search=bob", headers=alice_hdrs)
    assert r_dir.status_code == 200
    assert r_dir.json()["data"][0]["username"] == "bob"

    # 2. Stock movements
    assert (
        client.post(
            f"/api/v1/device-models/{seeded_data['model_mouse_id']}/stock/adjust",
            headers=admin_hdrs,
            json={"delta": 3, "version": 1, "reason": "E2E restock"},
        ).status_code
        == 200
    )
    r_mov = client.get(
        f"/api/v1/device-models/{seeded_data['model_mouse_id']}/stock/movements",
        headers=admin_hdrs,
    )
    assert r_mov.status_code == 200
    assert r_mov.json()["data"][0]["quantity_after"] == 6

    # 3. Overdue LOAN job + cleanup
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    r_loan = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={
            "device_id": seeded_data["dev1_id"],
            "to_user_id": seeded_data["bob_id"],
            "report_type": "LOAN",
            "due_at": (utc_now() - timedelta(days=1)).isoformat(),
        },
        files={"file": ("loan.png", PNG_BYTES, "image/png")},
    )
    assert r_loan.status_code == 201
    assert maint_mod.check_overdue_loans() >= 2
    assert maint_mod.check_overdue_loans() == 0
    assert "idempotency_keys" in maint_mod.cleanup_expired_records()

    # 4. Dashboard summary
    r_dash = client.get("/api/v1/dashboard/summary", headers=admin_hdrs)
    assert r_dash.status_code == 200
    assert r_dash.json()["data"]["overdue_loans"] == 1
