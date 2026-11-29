from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.jobs.warranty_job import check_expiring_warranties
from tests.conftest import login_headers


def test_auth_login_refresh_lockout_and_must_change_password(client: TestClient):
    # 1. Wrong password returns generic 401
    r = client.post("/api/v1/auth/login", json={"username": "alice", "password": "wrong"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_CREDENTIALS"

    # 2. Valid login + refresh rotation
    r = client.post("/api/v1/auth/login", json={"username": "alice", "password": "User@123456"})
    assert r.status_code == 200
    data = r.json()["data"]
    refresh_1 = data["refresh_token"]

    r_ref = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert r_ref.status_code == 200
    assert r_ref.json()["data"]["refresh_token"] != refresh_1

    # Old rotated refresh token cannot be reused
    r_ref_old = client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert r_ref_old.status_code == 401
    assert r_ref_old.json()["error"]["code"] == "TOKEN_REVOKED"

    # 3. Admin creates a new user without temp_password -> defaults to User@123456 & must_change_password=True
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    r_new = client.post(
        "/api/v1/users",
        headers=admin_hdrs,
        json={
            "username": "newbie",
            "email": "newbie@example.com",
            "full_name": "Newbie",
            "role": "USER",
        },
    )
    assert r_new.status_code == 201
    assert r_new.json()["data"]["temp_password"] == "User@123456"
    assert r_new.json()["data"]["user"]["must_change_password"] is True
    newbie_hdrs = login_headers(client, "newbie", "User@123456")

    r_blocked = client.get("/api/v1/devices", headers=newbie_hdrs)
    assert r_blocked.status_code == 403
    assert r_blocked.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"

    # Change password unlocks business routes
    r_cp = client.post(
        "/api/v1/auth/change-password",
        headers=newbie_hdrs,
        json={"current_password": "User@123456", "new_password": "NewStrong@123"},
    )
    assert r_cp.status_code == 200
    newbie_hdrs2 = login_headers(client, "newbie", "NewStrong@123")
    assert client.get("/api/v1/devices", headers=newbie_hdrs2).status_code == 200


def test_rate_limit_after_repeated_failures(client: TestClient):
    for _ in range(5):
        r = client.post("/api/v1/auth/login", json={"username": "bob", "password": "bad"})
        assert r.status_code == 401
    r_6 = client.post("/api/v1/auth/login", json={"username": "bob", "password": "bad"})
    assert r_6.status_code == 429
    assert r_6.json()["error"]["code"] == "RATE_LIMITED"


def test_rbac_and_device_ownership_hiding(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")

    # USER cannot create device
    r_forb = client.post(
        "/api/v1/devices",
        headers=admin_hdrs if False else alice_hdrs,
        json={
            "model_id": seeded_data["model_dell_id"],
            "name": "X",
            "asset_tag": "TAG-X",
            "serial_number": "SN-X",
        },
    )
    assert r_forb.status_code == 403

    # Assign dev1 to alice
    r_assign = client.post(
        "/api/v1/assignments",
        headers=admin_hdrs,
        json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
    )
    assert r_assign.status_code == 201

    # Alice sees dev1 without purchase_price / supplier
    r_alice = client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=alice_hdrs)
    assert r_alice.status_code == 200
    assert "purchase_price" not in r_alice.json()["data"]
    assert "supplier" not in r_alice.json()["data"]

    # Bob probing dev1 ID gets 404 (not 403)
    r_bob = client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=bob_hdrs)
    assert r_bob.status_code == 404


def test_handover_a_to_b_with_file_upload_and_confirm(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")

    # Assign dev1 to alice
    r_a = client.post(
        "/api/v1/assignments",
        headers=admin_hdrs,
        json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
    )
    assert r_a.status_code == 201

    # Invalid file type rejected (415)
    r_bad = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"]},
        files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert r_bad.status_code == 415

    # Valid PNG upload transitions ownership immediately from Alice to Bob
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_ok = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "note": "Good condition"},
        files={"file": ("handover.png", png_bytes, "image/png")},
    )
    assert r_ok.status_code == 201
    handover_id = r_ok.json()["data"]["id"]
    attachment_id = r_ok.json()["data"]["attachments"][0]["id"]

    # Bob now holds dev1; Alice no longer holds dev1
    assert client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=bob_hdrs).status_code == 200
    assert client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=alice_hdrs).status_code == 404

    # Admin sees current_holder_username='bob' on device and assigned_devices on Bob's user record
    r_dev_admin = client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=admin_hdrs)
    assert r_dev_admin.status_code == 200
    assert r_dev_admin.json()["data"]["current_holder_username"] == "bob"

    # unassigned_only=true excludes dev1 (held by bob) and keeps dev2 (IN_STOCK)
    r_unassigned = client.get("/api/v1/devices?unassigned_only=true", headers=admin_hdrs)
    assert r_unassigned.status_code == 200
    unassigned_ids = [d["id"] for d in r_unassigned.json()["data"]]
    assert seeded_data["dev1_id"] not in unassigned_ids
    assert seeded_data["dev2_id"] in unassigned_ids

    r_bob_admin = client.get(f"/api/v1/users/{seeded_data['bob_id']}", headers=admin_hdrs)
    assert r_bob_admin.status_code == 200
    assert len(r_bob_admin.json()["data"]["assigned_devices"]) == 1
    assert r_bob_admin.json()["data"]["assigned_devices"][0]["id"] == seeded_data["dev1_id"]

    # Assignment history preserves both Alice's closed record and Bob's active record
    r_hist = client.get(
        f"/api/v1/assignments?device_id={seeded_data['dev1_id']}", headers=admin_hdrs
    )
    assert r_hist.status_code == 200
    hist_items = r_hist.json()["data"]
    assert len(hist_items) == 2
    assert hist_items[0]["assigned_to_username"] == "bob"
    assert hist_items[0]["returned_at"] is None
    assert hist_items[1]["assigned_to_username"] == "alice"
    assert hist_items[1]["returned_at"] is not None

    # Download attachment works for Bob & Admin with nosniff header
    r_dl = client.get(f"/api/v1/attachments/{attachment_id}/download", headers=bob_hdrs)
    assert r_dl.status_code == 200
    assert r_dl.headers.get("X-Content-Type-Options") == "nosniff"
    assert "attachment" in (r_dl.headers.get("Content-Disposition") or "")
    assert r_dl.content == png_bytes

    # Admin confirms handover
    r_conf = client.post(
        f"/api/v1/handovers/{handover_id}/confirm",
        headers=admin_hdrs,
        json={"status": "CONFIRMED", "note": "Verified"},
    )
    assert r_conf.status_code == 200
    assert r_conf.json()["data"]["status"] == "CONFIRMED"


def test_audit_logs_append_only_trigger_and_cursor_pagination(
    client: TestClient, test_session_factory, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    # Trigger a couple of audit events
    client.post(
        "/api/v1/requests",
        headers=admin_hdrs,
        json={"reason": "Test 1", "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}]},
    )
    client.post(
        "/api/v1/requests",
        headers=admin_hdrs,
        json={"reason": "Test 2", "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}]},
    )

    # Cursor pagination
    r1 = client.get("/api/v1/logs/audit?limit=1", headers=admin_hdrs)
    assert r1.status_code == 200
    assert r1.json()["meta"]["has_more"] is True
    cursor = r1.json()["meta"]["next_cursor"]
    r2 = client.get(f"/api/v1/logs/audit?limit=1&cursor={cursor}", headers=admin_hdrs)
    assert r2.status_code == 200
    assert r2.json()["data"][0]["id"] != r1.json()["data"][0]["id"]

    # SQLite trigger blocks UPDATE & DELETE on audit_logs
    with test_session_factory() as session:
        try:
            session.execute(text("UPDATE audit_logs SET action = 'TAMPERED'"))
            assert False, "Expected SQLite trigger to block UPDATE"
        except Exception as exc:
            assert "append-only" in str(exc).lower()
            session.rollback()

        try:
            session.execute(text("DELETE FROM audit_logs"))
            assert False, "Expected SQLite trigger to block DELETE"
        except Exception as exc:
            assert "append-only" in str(exc).lower()
            session.rollback()


def test_idempotency_key_replay_and_conflict(client: TestClient, seeded_data: dict):
    alice_hdrs = login_headers(client, "alice", "User@123456")
    payload = {
        "reason": "Need a mouse",
        "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}],
    }
    hdrs = {**alice_hdrs, "Idempotency-Key": "req-key-001"}
    r1 = client.post("/api/v1/requests", headers=hdrs, json=payload)
    r2 = client.post("/api/v1/requests", headers=hdrs, json=payload)
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["data"]["id"] == r2.json()["data"]["id"]

    # Different payload with same key -> 409 IDEMPOTENCY_CONFLICT
    r3 = client.post(
        "/api/v1/requests",
        headers=hdrs,
        json={
            "reason": "Different reason",
            "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}],
        },
    )
    assert r3.status_code == 409
    assert r3.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_user_self_profile_update(client: TestClient, seeded_data: dict):
    alice_hdrs = login_headers(client, "alice", "User@123456")
    admin_hdrs = login_headers(client, "admin", "Admin@123456")

    r_upd = client.patch(
        "/api/v1/users/me",
        headers=alice_hdrs,
        json={
            "full_name": "Alice Updated",
            "email": "alice.new@example.com",
            "date_of_birth": "1997-04-12",
            "phone": "0909888777",
            "version": 1,
        },
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["data"]["full_name"] == "Alice Updated"
    assert r_upd.json()["data"]["email"] == "alice.new@example.com"
    assert r_upd.json()["data"]["date_of_birth"] == "1997-04-12"
    assert r_upd.json()["data"]["phone"] == "0909888777"
    assert r_upd.json()["data"]["assigned_devices_count"] == 0
    assert r_upd.json()["data"]["version"] == 2

    # Assign 1 device to Alice -> assigned_devices_count becomes 1 on /users/{id} and /auth/me
    r_assign = client.post(
        "/api/v1/assignments",
        headers=admin_hdrs,
        json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
    )
    assert r_assign.status_code == 201
    r_me = client.get("/api/v1/auth/me", headers=alice_hdrs)
    assert r_me.status_code == 200
    assert r_me.json()["data"]["assigned_devices_count"] == 1

    # Stale version rejected with 409 OPTIMISTIC_LOCK_CONFLICT
    r_stale = client.patch(
        "/api/v1/users/me",
        headers=alice_hdrs,
        json={"full_name": "Stale", "version": 1},
    )
    assert r_stale.status_code == 409
    assert r_stale.json()["error"]["code"] == "OPTIMISTIC_LOCK_CONFLICT"


def test_soft_delete_and_recreate_same_username_email(client: TestClient):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    payload = {
        "username": "recreate_me",
        "email": "recreate@example.com",
        "full_name": "Recreate User",
        "role": "USER",
    }
    r1 = client.post("/api/v1/users", headers=admin_hdrs, json=payload)
    assert r1.status_code == 201
    uid1 = r1.json()["data"]["user"]["id"]

    r_del = client.delete(f"/api/v1/users/{uid1}", headers=admin_hdrs)
    assert r_del.status_code == 200

    # Recreating with the exact same username & email succeeds
    r2 = client.post("/api/v1/users", headers=admin_hdrs, json=payload)
    assert r2.status_code == 201
    uid2 = r2.json()["data"]["user"]["id"]
    assert uid2 != uid1

    r_list = client.get("/api/v1/users?search=recreate_me", headers=admin_hdrs)
    assert r_list.status_code == 200
    assert len(r_list.json()["data"]) == 1
    assert r_list.json()["data"][0]["id"] == uid2


def test_create_device_without_model_id_and_with_quantity(client: TestClient):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    r = client.post(
        "/api/v1/devices",
        headers=admin_hdrs,
        json={
            "name": "ThinkPad X1",
            "asset_tag": "IT-TP",
            "serial_number": "SN-TP",
            "quantity": 3,
            "purchase_price": 30000000,
            "supplier": "Lenovo VN",
        },
    )
    assert r.status_code == 201
    created = r.json()["data"]
    assert isinstance(created, list)
    assert len(created) == 3
    assert [d["asset_tag"] for d in created] == ["IT-TP-1", "IT-TP-2", "IT-TP-3"]


def test_handover_rejected_reverts_to_sender_and_loan_auto_confirms(
    client: TestClient, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"

    # Assign dev1 to Alice
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )

    # 1. Alice creates TRANSFER handover to Bob -> PENDING_CONFIRM
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={
            "device_id": seeded_data["dev1_id"],
            "to_user_id": seeded_data["bob_id"],
            "report_type": "TRANSFER",
        },
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    assert r_tr.status_code == 201
    assert r_tr.json()["data"]["status"] == "PENDING_CONFIRM"
    tr_id = r_tr.json()["data"]["id"]

    # Admin disputes/rejects -> device reverts back to Alice & both users notified
    r_rej = client.post(
        f"/api/v1/handovers/{tr_id}/confirm",
        headers=admin_hdrs,
        json={"status": "DISPUTED", "note": "Sai biên bản"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["data"]["status"] == "DISPUTED"

    # Alice holds dev1 again, Bob does not
    assert client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=alice_hdrs).status_code == 200
    assert client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=bob_hdrs).status_code == 404

    # Alice & Bob both received notification
    assert client.get("/api/v1/notifications/unread-count", headers=alice_hdrs).json()["data"]["unread_count"] >= 1
    assert client.get("/api/v1/notifications/unread-count", headers=bob_hdrs).json()["data"]["unread_count"] >= 1

    # 2. Alice creates LOAN (cho mượn) to Bob -> auto CONFIRMED immediately
    r_loan = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={
            "device_id": seeded_data["dev1_id"],
            "to_user_id": seeded_data["bob_id"],
            "report_type": "LOAN",
            "note": "Cho mượn 3 ngày",
        },
        files={"file": ("loan.png", png_bytes, "image/png")},
    )
    assert r_loan.status_code == 201
    assert r_loan.json()["data"]["report_type"] == "LOAN"
    assert r_loan.json()["data"]["status"] == "CONFIRMED"
    assert client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=bob_hdrs).status_code == 200


def test_upgrades_location_stock_movements_directory_dashboard_and_jobs(
    client: TestClient, test_session_factory, seeded_data: dict, monkeypatch
):
    from datetime import timedelta
    from app.core.database import utc_now
    import app.jobs.maintenance_jobs as maint_mod

    monkeypatch.setattr(maint_mod, "SessionLocal", test_session_factory)
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")

    # 1. User directory accessible to USER role
    r_dir = client.get("/api/v1/users/directory?search=bob", headers=alice_hdrs)
    assert r_dir.status_code == 200
    assert len(r_dir.json()["data"]) == 1
    assert r_dir.json()["data"][0]["username"] == "bob"

    # 2. Device location supported
    r_dev = client.post(
        "/api/v1/devices",
        headers=admin_hdrs,
        json={
            "name": "Monitor Loc",
            "asset_tag": "IT-LOC-1",
            "serial_number": "SN-LOC-1",
            "location": "Tang 3 - Phong IT",
        },
    )
    assert r_dev.status_code == 201
    assert r_dev.json()["data"]["location"] == "Tang 3 - Phong IT"

    # 3. Stock movements recorded on adjust_stock & fulfill
    r_adj = client.post(
        f"/api/v1/device-models/{seeded_data['model_mouse_id']}/stock/adjust",
        headers=admin_hdrs,
        json={"delta": 2, "version": 1, "reason": "Restock"},
    )
    assert r_adj.status_code == 200
    r_mov = client.get(
        f"/api/v1/device-models/{seeded_data['model_mouse_id']}/stock/movements",
        headers=admin_hdrs,
    )
    assert r_mov.status_code == 200
    assert r_mov.json()["data"][0]["movement_type"] == "IMPORT"
    assert r_mov.json()["data"][0]["quantity_delta"] == 2
    assert r_mov.json()["data"][0]["quantity_after"] == 5

    # 4. Pending TRANSFER blocks B from transferring further & overdue LOAN job notifies
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    assert r_tr.status_code == 201
    # Bob cannot transfer while PENDING_CONFIRM (blocked at root with HANDOVER_PENDING_CONFIRM)
    r_b_block = client.post(
        "/api/v1/handovers",
        headers=bob_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["alice_id"], "report_type": "TRANSFER"},
        files={"file": ("tr2.png", png_bytes, "image/png")},
    )
    assert r_b_block.status_code == 409
    assert r_b_block.json()["error"]["code"] == "HANDOVER_PENDING_CONFIRM"

    # Confirm transfer, then Bob creates overdue LOAN to Alice
    assert (
        client.post(
            f"/api/v1/handovers/{r_tr.json()['data']['id']}/confirm",
            headers=admin_hdrs,
            json={"status": "CONFIRMED"},
        ).status_code
        == 200
    )
    past_due = (utc_now() - timedelta(days=2)).isoformat()
    r_loan = client.post(
        "/api/v1/handovers",
        headers=bob_hdrs,
        data={
            "device_id": seeded_data["dev1_id"],
            "to_user_id": seeded_data["alice_id"],
            "report_type": "LOAN",
            "due_at": past_due,
        },
        files={"file": ("loan.png", png_bytes, "image/png")},
    )
    assert r_loan.status_code == 201
    assert maint_mod.check_overdue_loans() >= 2
    assert maint_mod.check_overdue_loans() == 0  # Deduplicated

    # 5. Dashboard summary
    r_dash = client.get("/api/v1/dashboard/summary", headers=admin_hdrs)
    assert r_dash.status_code == 200
    assert r_dash.json()["data"]["total_devices"] >= 3
    assert r_dash.json()["data"]["overdue_loans"] == 1

    # 6. Cleanup expired records runs cleanly
    res_clean = maint_mod.cleanup_expired_records()
    assert set(res_clean.keys()) == {"idempotency_keys", "refresh_tokens", "login_attempts"}


def test_disputed_409_partial_fulfill_search_attachment_auth_and_auth_me(
    client: TestClient, test_session_factory, seeded_data: dict
):
    from sqlalchemy import update
    from app.core.database import utc_now
    from app.modules.assignments.models import Assignment

    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")

    # 1. GET /auth/me returns role, is_active & must_change_password even when must_change_password=True
    r_me_admin = client.get("/api/v1/auth/me", headers=admin_hdrs).json()["data"]
    assert r_me_admin["role"] == "ADMIN"
    assert r_me_admin["is_active"] is True
    assert r_me_admin["must_change_password"] is False

    # 2. Search devices by serial_number, asset_tag, name, and escaped '%' wildcard
    assert len(client.get("/api/v1/devices?search=SN-001", headers=admin_hdrs).json()["data"]) == 1
    assert len(client.get("/api/v1/devices?search=TAG-002", headers=admin_hdrs).json()["data"]) == 1
    assert len(client.get("/api/v1/devices?search=Dell", headers=admin_hdrs).json()["data"]) == 2
    assert len(client.get("/api/v1/devices?search=%25", headers=admin_hdrs).json()["data"]) == 0
    # Regular user searching another user's device gets 200 with empty list (not 403)
    r_user_search = client.get("/api/v1/devices?search=TAG-002", headers=alice_hdrs)
    assert r_user_search.status_code == 200
    assert r_user_search.json()["data"] == []

    # 3. Attachment download blocks unrelated 3rd user (404) & DISPUTED returns 409 if B no longer holds device
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    assert r_tr.status_code == 201
    tr_data = r_tr.json()["data"]
    att_id = tr_data["attachments"][0]["id"]

    # Unrelated user (charlie2) with must_change_password=True can still call /auth/me (200) and gets 404 on attachment
    client.post(
        "/api/v1/users",
        headers=admin_hdrs,
        json={"username": "charlie2", "email": "c2@example.com", "full_name": "C2", "role": "USER", "temp_password": "User@123456"},
    )
    c2_hdrs = login_headers(client, "charlie2", "User@123456")
    r_c2_me = client.get("/api/v1/auth/me", headers=c2_hdrs)
    assert r_c2_me.status_code == 200
    assert r_c2_me.json()["data"]["must_change_password"] is True
    assert r_c2_me.json()["data"]["is_active"] is True
    assert r_c2_me.json()["data"]["role"] == "USER"
    client.post("/api/v1/auth/change-password", headers=c2_hdrs, json={"current_password": "User@123456", "new_password": "UserNew@123456"})
    c2_hdrs = login_headers(client, "charlie2", "UserNew@123456")
    assert client.get(f"/api/v1/attachments/{att_id}/download", headers=c2_hdrs).status_code == 404

    # Simulate B's assignment already closed (reassigned to C) -> Admin DISPUTED returns 409
    with test_session_factory() as session:
        session.execute(
            update(Assignment)
            .where(Assignment.id == tr_data["new_assignment_id"])
            .values(returned_at=utc_now())
        )
        session.commit()

    r_disp_conflict = client.post(
        f"/api/v1/handovers/{tr_data['id']}/confirm",
        headers=admin_hdrs,
        json={"status": "DISPUTED"},
    )
    assert r_disp_conflict.status_code == 409

    # 4. PARTIALLY_FULFILLED multi-item request: 1 Dell (available) + 5 mice (only 3 in stock)
    r_req = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={
            "reason": "Multi-item partial test",
            "items": [
                {"model_id": seeded_data["model_dell_id"], "quantity_requested": 1},
                {"model_id": seeded_data["model_mouse_id"], "quantity_requested": 5},
            ],
        },
    )
    assert r_req.status_code == 201
    req_id = r_req.json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{req_id}/approve", headers=admin_hdrs).status_code == 200

    r_part = client.post(f"/api/v1/requests/{req_id}/fulfill", headers=admin_hdrs, json={})
    assert r_part.status_code == 200
    assert r_part.json()["data"]["status"] == "PARTIALLY_FULFILLED"
    items_by_model = {i["model_id"]: i for i in r_part.json()["data"]["items"]}
    assert items_by_model[seeded_data["model_dell_id"]]["quantity_fulfilled"] == 1
    assert items_by_model[seeded_data["model_mouse_id"]]["quantity_fulfilled"] == 3

    # Backlog endpoint returns remaining 2 mice in FIFO order
    r_backlog = client.get("/api/v1/requests/backlog", headers=admin_hdrs)
    assert r_backlog.status_code == 200
    assert len(r_backlog.json()["data"]) == 1
    assert r_backlog.json()["data"][0]["quantity_remaining"] == 2

    # Restock 2 more mice -> fulfill remaining -> FULFILLED
    assert (
        client.post(
            f"/api/v1/device-models/{seeded_data['model_mouse_id']}/stock/adjust",
            headers=admin_hdrs,
            json={"delta": 2, "version": 2, "reason": "Restock remaining"},
        ).status_code
        == 200
    )
    r_full = client.post(f"/api/v1/requests/{req_id}/fulfill", headers=admin_hdrs, json={})
    assert r_full.status_code == 200
    assert r_full.json()["data"]["status"] == "FULFILLED"

    # 5. Admin can also close an APPROVED request with 0 fulfilled -> CLOSED
    r_app_req = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "Close from approved", "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}]},
    )
    app_req_id = r_app_req.json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{app_req_id}/approve", headers=admin_hdrs).status_code == 200
    r_closed_app = client.post(f"/api/v1/requests/{app_req_id}/close", headers=admin_hdrs)
    assert r_closed_app.status_code == 200
    assert r_closed_app.json()["data"]["status"] == "CLOSED"
    assert r_closed_app.json()["data"]["items"][0]["quantity_fulfilled"] == 0


@pytest.mark.tc("TC-ASN-09")
def test_admin_reclaim_during_pending_handover_marks_disputed_and_notifies(
    client: TestClient, seeded_data: dict
):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")

    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )

    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    assert r_tr.status_code == 201
    tr_data = r_tr.json()["data"]

    # Admin reclaims the device while handover is still PENDING_CONFIRM
    r_ret = client.post(
        f"/api/v1/assignments/{tr_data['new_assignment_id']}/return",
        headers=admin_hdrs,
        json={"target_status": "IN_STOCK", "note": "Thu hoi khan cap"},
    )
    assert r_ret.status_code == 200
    assert r_ret.json()["data"]["returned_at"] is not None

    # Device is back IN_STOCK
    dev_detail = client.get(f"/api/v1/devices/{seeded_data['dev1_id']}", headers=admin_hdrs).json()["data"]
    assert dev_detail["status"] == "IN_STOCK"

    # Handover report is now DISPUTED
    ho_detail = client.get(f"/api/v1/handovers/{tr_data['id']}", headers=admin_hdrs).json()["data"]
    assert ho_detail["status"] == "DISPUTED"
    assert "Thu hoi khan cap" in (ho_detail["note"] or "")

    # Re-confirming returns 409 HANDOVER_ALREADY_PROCESSED
    r_reconfirm = client.post(
        f"/api/v1/handovers/{tr_data['id']}/confirm",
        headers=admin_hdrs,
        json={"status": "CONFIRMED"},
    )
    assert r_reconfirm.status_code == 409
    assert r_reconfirm.json()["error"]["code"] == "HANDOVER_ALREADY_PROCESSED"

    # Alice, Bob, and Admin all received HANDOVER_CONFIRMED notification (marked DISPUTED)
    for hdrs in (alice_hdrs, bob_hdrs, admin_hdrs):
        notifs = client.get("/api/v1/notifications", headers=hdrs).json()["data"]
        assert any(
            n["type"] == "HANDOVER_CONFIRMED"
            and n["entity_id"] == tr_data["id"]
            and "DISPUTED" in n["message"]
            for n in notifs
        )


def test_lock_user_reclaims_active_devices(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev2_id"], "assigned_to_user_id": seeded_data["bob_id"]},
        ).status_code
        == 201
    )
    assert client.post(f"/api/v1/users/{seeded_data['bob_id']}/lock", headers=admin_hdrs).status_code == 200
    dev2 = client.get(f"/api/v1/devices/{seeded_data['dev2_id']}", headers=admin_hdrs).json()["data"]
    assert dev2["status"] == "IN_STOCK"
    assert dev2["current_holder_id"] is None


@pytest.mark.tc("TC-DEV-03")
def test_device_visibility_search_validation_and_escaping(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")

    # Search length validation (1..100)
    assert client.get("/api/v1/devices?search=", headers=admin_hdrs).status_code == 422
    assert client.get(f"/api/v1/devices?search={'a' * 101}", headers=admin_hdrs).status_code == 422
    # Underscore wildcard is escaped (does not match SN-001 or TAG-001)
    assert client.get("/api/v1/devices?search=_", headers=admin_hdrs).json()["data"] == []

    # Assign dev1 to Alice -> Alice can search her own device by serial_number, but gets 404 on dev2
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    r_own = client.get("/api/v1/devices?search=SN-001", headers=alice_hdrs)
    assert r_own.status_code == 200
    assert len(r_own.json()["data"]) == 1
    assert r_own.json()["data"][0]["id"] == seeded_data["dev1_id"]
    assert client.get(f"/api/v1/devices/{seeded_data['dev2_id']}", headers=alice_hdrs).status_code == 404


@pytest.mark.tc("TC-NOTIF-02")
def test_pending_handover_alert_job_dedup(
    client: TestClient, test_session_factory, seeded_data: dict, monkeypatch
):
    from datetime import timedelta
    from sqlalchemy import update
    from app.core.database import utc_now
    from app.jobs import maintenance_jobs as maint_mod
    from app.modules.assignments.models import HandoverReport

    monkeypatch.setattr(maint_mod, "SessionLocal", test_session_factory)

    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")

    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    assert r_tr.status_code == 201
    ho_id = r_tr.json()["data"]["id"]

    # Backdate created_at by 4 days (> default HANDOVER_PENDING_ALERT_DAYS=3)
    with test_session_factory() as session:
        session.execute(
            update(HandoverReport)
            .where(HandoverReport.id == ho_id)
            .values(created_at=utc_now() - timedelta(days=4))
        )
        session.commit()

    first_count = maint_mod.check_pending_handovers_too_long()
    assert first_count >= 1
    # Running again same day is deduplicated
    assert maint_mod.check_pending_handovers_too_long() == 0

    # Status remains PENDING_CONFIRM (never auto-approved or auto-rejected)
    ho_detail = client.get(f"/api/v1/handovers/{ho_id}", headers=admin_hdrs).json()["data"]
    assert ho_detail["status"] == "PENDING_CONFIRM"


@pytest.mark.tc("TC-AUTH-06")
def test_auth_me_exempt_from_must_change_password_gate(client: TestClient):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    assert (
        client.post(
            "/api/v1/users",
            headers=admin_hdrs,
            json={"username": "newbie_me", "email": "newbie@example.com", "full_name": "Newbie", "role": "USER"},
        ).status_code
        == 201
    )
    new_hdrs = login_headers(client, "newbie_me", "User@123456")
    r_me = client.get("/api/v1/auth/me", headers=new_hdrs)
    assert r_me.status_code == 200
    assert r_me.json()["data"]["must_change_password"] is True
    assert r_me.json()["data"]["role"] == "USER"

    r_dev = client.get("/api/v1/devices", headers=new_hdrs)
    assert r_dev.status_code == 403
    assert r_dev.json()["error"]["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.tc("TC-ASN-07")
def test_pending_transfer_blocks_both_new_transfer_and_loan(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")

    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    assert (
        client.post(
            "/api/v1/handovers",
            headers=alice_hdrs,
            data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
            files={"file": ("tr.png", png_bytes, "image/png")},
        ).status_code
        == 201
    )
    for hdrs, rtype in ((bob_hdrs, "TRANSFER"), (bob_hdrs, "LOAN"), (alice_hdrs, "LOAN")):
        r_blk = client.post(
            "/api/v1/handovers",
            headers=hdrs,
            data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["admin_id"], "report_type": rtype},
            files={"file": ("blk.png", png_bytes, "image/png")},
        )
        assert r_blk.status_code == 409
        assert r_blk.json()["error"]["code"] == "HANDOVER_PENDING_CONFIRM"


@pytest.mark.tc("TC-ASN-08")
def test_disputed_returns_409_if_recipient_no_longer_holds(
    client: TestClient, test_session_factory, seeded_data: dict
):
    from sqlalchemy import update
    from app.core.database import utc_now
    from app.modules.assignments.models import Assignment

    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    tr_data = r_tr.json()["data"]
    with test_session_factory() as db:
        db.execute(
            update(Assignment)
            .where(Assignment.id == tr_data["new_assignment_id"])
            .values(returned_at=utc_now())
        )
        db.commit()

    r_disp = client.post(
        f"/api/v1/handovers/{tr_data['id']}/confirm",
        headers=admin_hdrs,
        json={"status": "DISPUTED"},
    )
    assert r_disp.status_code == 409


@pytest.mark.tc("TC-ASN-11")
def test_attachment_download_auth_and_nosniff(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    bob_hdrs = login_headers(client, "bob", "User@123456")
    client.post(
        "/api/v1/users",
        headers=admin_hdrs,
        json={"username": "outsider", "email": "out@example.com", "full_name": "Out", "role": "USER"},
    )
    out_hdrs = login_headers(client, "outsider", "User@123456")
    client.post("/api/v1/auth/change-password", headers=out_hdrs, json={"current_password": "User@123456", "new_password": "UserNew@123456"})
    out_hdrs = login_headers(client, "outsider", "UserNew@123456")

    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    att_id = r_tr.json()["data"]["attachments"][0]["id"]

    for hdrs in (alice_hdrs, bob_hdrs, admin_hdrs):
        r_dl = client.get(f"/api/v1/attachments/{att_id}/download", headers=hdrs)
        assert r_dl.status_code == 200
        assert r_dl.headers.get("x-content-type-options") == "nosniff"
    assert client.get(f"/api/v1/attachments/{att_id}/download", headers=out_hdrs).status_code == 404
    assert client.get("/api/v1/attachments/nonexistent-id/download", headers=admin_hdrs).status_code == 404


@pytest.mark.tc("TC-REQ-05")
def test_close_request_from_approved_partial_and_invalid_states(client: TestClient, seeded_data: dict):
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")

    # 1. PENDING -> close -> 409
    r_pend = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "Close pending", "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}]},
    )
    pend_id = r_pend.json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{pend_id}/close", headers=admin_hdrs).status_code == 409

    # 2. APPROVED -> close -> CLOSED (stock untouched)
    assert client.post(f"/api/v1/requests/{pend_id}/approve", headers=admin_hdrs).status_code == 200
    r_c1 = client.post(f"/api/v1/requests/{pend_id}/close", headers=admin_hdrs)
    assert r_c1.status_code == 200
    assert r_c1.json()["data"]["status"] == "CLOSED"
    # Re-close CLOSED -> 409
    assert client.post(f"/api/v1/requests/{pend_id}/close", headers=admin_hdrs).status_code == 409


@pytest.mark.tc("TC-REQ-07")
def test_backlog_fifo_order_by_original_created_at(
    client: TestClient, test_session_factory, seeded_data: dict
):
    from datetime import timedelta
    from sqlalchemy import update
    from app.core.database import utc_now
    from app.modules.requests.models import Request

    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    r1 = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "First FIFO", "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 5}]},
    ).json()["data"]["id"]
    r2 = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={"reason": "Second FIFO", "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 5}]},
    ).json()["data"]["id"]

    with test_session_factory() as db:
        db.execute(update(Request).where(Request.id == r1).values(created_at=utc_now() - timedelta(hours=2)))
        db.execute(update(Request).where(Request.id == r2).values(created_at=utc_now() - timedelta(hours=1)))
        db.commit()

    assert client.post(f"/api/v1/requests/{r1}/approve", headers=admin_hdrs).status_code == 200
    assert client.post(f"/api/v1/requests/{r2}/approve", headers=admin_hdrs).status_code == 200
    # Partially fulfill r1 (3/5) -> still keeps original created_at first in backlog
    assert client.post(f"/api/v1/requests/{r1}/fulfill", headers=admin_hdrs, json={}).status_code == 200

    backlog = client.get("/api/v1/requests/backlog", headers=admin_hdrs).json()["data"]
    assert [b["request_id"] for b in backlog] == [r1, r2]
