from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.modules.devices.models import StockItem
from app.modules.requests.models import Request
from tests.conftest import assert_handover_assignment_invariants, login_headers


@pytest.mark.tc("TC-REQ-03")
def test_concurrent_assign_same_asset_only_one_succeeds(
    client: TestClient, seeded_data: dict
):
    """Scenario 1: 20 concurrent requests trying to assign the same IN_STOCK device -> exactly 1 wins."""
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    device_id = seeded_data["dev1_id"]
    target_users = [seeded_data["alice_id"], seeded_data["bob_id"]]

    def _assign(idx: int) -> int:
        res = client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": device_id, "assigned_to_user_id": target_users[idx % 2]},
        )
        return res.status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(_assign, range(20)))

    assert statuses.count(201) == 1
    assert statuses.count(409) == 19


def test_concurrent_approve_reject_same_request_only_one_wins(
    client: TestClient, seeded_data: dict
):
    """Scenario 2: 20 concurrent approve/reject calls on the same PENDING request -> exactly 1 wins."""
    alice_hdrs = login_headers(client, "alice", "User@123456")
    admin_hdrs = login_headers(client, "admin", "Admin@123456")

    r_req = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={
            "reason": "Need laptop",
            "items": [{"model_id": seeded_data["model_dell_id"], "quantity_requested": 1}],
        },
    )
    assert r_req.status_code == 201
    req_id = r_req.json()["data"]["id"]

    def _race(idx: int) -> int:
        if idx % 2 == 0:
            r = client.post(f"/api/v1/requests/{req_id}/approve", headers=admin_hdrs)
        else:
            r = client.post(
                f"/api/v1/requests/{req_id}/reject",
                headers=admin_hdrs,
                json={"reject_reason": "No budget"},
            )
        return r.status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(_race, range(20)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 19


def test_concurrent_optimistic_lock_device_update(client: TestClient, seeded_data: dict):
    """Scenario 3: 10 concurrent PATCH /devices/{id} with same version=1 -> exactly 1 wins."""
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    dev_id = seeded_data["dev1_id"]

    def _patch(idx: int) -> int:
        r = client.patch(
            f"/api/v1/devices/{dev_id}",
            headers=admin_hdrs,
            json={"name": f"Updated #{idx}", "version": 1},
        )
        return r.status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(_patch, range(10)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 9


def test_concurrent_consumable_3_mice_20_requests_only_3_succeed(
    client: TestClient, test_session_factory, seeded_data: dict
):
    """Scenario 4a: 3 mice in stock, 20 concurrent requests -> 20 PENDING, then 20 concurrent fulfill -> exactly 3 succeed, stock=0."""
    alice_hdrs = login_headers(client, "alice", "User@123456")
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    mouse_model_id = seeded_data["model_mouse_id"]

    def _create_req(idx: int) -> str:
        r = client.post(
            "/api/v1/requests",
            headers=alice_hdrs,
            json={
                "reason": f"Need mouse #{idx}",
                "items": [{"model_id": mouse_model_id, "quantity_requested": 1}],
            },
        )
        assert r.status_code == 201, r.text
        return r.json()["data"]["id"]

    with ThreadPoolExecutor(max_workers=20) as pool:
        req_ids = list(pool.map(_create_req, range(20)))

    assert len(req_ids) == 20

    # Approve all 20
    for rid in req_ids:
        r_app = client.post(f"/api/v1/requests/{rid}/approve", headers=admin_hdrs)
        assert r_app.status_code == 200

    # Concurrent fulfill of all 20
    def _fulfill(rid: str) -> tuple[int, str | None]:
        r = client.post(f"/api/v1/requests/{rid}/fulfill", headers=admin_hdrs, json={})
        code = None if r.status_code == 200 else r.json()["error"]["code"]
        return r.status_code, code

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(_fulfill, req_ids))

    ok_count = sum(1 for st, _ in results if st == 200)
    oos_count = sum(1 for st, code in results if st == 409 and code == "OUT_OF_STOCK")
    assert ok_count == 3
    assert oos_count == 17

    with test_session_factory() as session:
        stock = session.scalar(select(StockItem).where(StockItem.model_id == mouse_model_id))
        assert stock is not None
        assert stock.quantity == 0


def test_concurrent_asset_pool_2_laptops_10_fulfills(client: TestClient, seeded_data: dict):
    """Scenario 4b: 2 laptops IN_STOCK, 10 concurrent fulfill calls requesting '1 laptop of model' -> exactly 2 succeed."""
    alice_hdrs = login_headers(client, "alice", "User@123456")
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    dell_model_id = seeded_data["model_dell_id"]

    req_ids: list[str] = []
    for i in range(10):
        r = client.post(
            "/api/v1/requests",
            headers=alice_hdrs,
            json={
                "reason": f"Need laptop #{i}",
                "items": [{"model_id": dell_model_id, "quantity_requested": 1}],
            },
        )
        assert r.status_code == 201
        rid = r.json()["data"]["id"]
        assert client.post(f"/api/v1/requests/{rid}/approve", headers=admin_hdrs).status_code == 200
        req_ids.append(rid)

    def _fulfill(rid: str) -> int:
        return client.post(f"/api/v1/requests/{rid}/fulfill", headers=admin_hdrs, json={}).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(_fulfill, req_ids))

    assert statuses.count(200) == 2
    assert statuses.count(409) == 8


def test_concurrent_idempotency_key_creates_single_request(
    client: TestClient, test_session_factory, seeded_data: dict
):
    """Scenario 5: 5 concurrent POSTs with same Idempotency-Key -> only 1 Request created in DB."""
    alice_hdrs = login_headers(client, "alice", "User@123456")
    hdrs = {**alice_hdrs, "Idempotency-Key": "concurrent-double-click-key"}
    payload = {
        "reason": "Double click test",
        "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}],
    }

    def _post(_i: int) -> tuple[int, str | None]:
        r = client.post("/api/v1/requests", headers=hdrs, json=payload)
        rid = r.json()["data"]["id"] if r.status_code == 201 else None
        return r.status_code, rid

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(_post, range(5)))

    # All requests either succeeded with the same ID or hit sqlite unique race; at least 1 succeeded and DB has exactly 1 row
    created_ids = {rid for st, rid in results if st == 201 and rid}
    assert len(created_ids) == 1

    with test_session_factory() as session:
        count = session.scalar(
            select(func.count(Request.id)).where(Request.reason == "Double click test")
        )
        assert count == 1


@pytest.mark.tc("TC-REQ-06")
def test_concurrent_two_admins_fulfill_same_request_only_one_succeeds(
    client: TestClient, seeded_data: dict
):
    """Scenario 6: 10 concurrent fulfill calls on the same APPROVED request -> exactly 1 wins (200), 9 get 409."""
    alice_hdrs = login_headers(client, "alice", "User@123456")
    admin_hdrs = login_headers(client, "admin", "Admin@123456")

    r = client.post(
        "/api/v1/requests",
        headers=alice_hdrs,
        json={
            "reason": "Race fulfill same request",
            "items": [{"model_id": seeded_data["model_mouse_id"], "quantity_requested": 1}],
        },
    )
    assert r.status_code == 201
    req_id = r.json()["data"]["id"]
    assert client.post(f"/api/v1/requests/{req_id}/approve", headers=admin_hdrs).status_code == 200

    def _fulfill(_i: int) -> int:
        return client.post(f"/api/v1/requests/{req_id}/fulfill", headers=admin_hdrs, json={}).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(_fulfill, range(10)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 9


@pytest.mark.tc("TC-ASN-10")
def test_concurrent_two_admins_confirm_or_dispute_handover_only_one_wins(
    client: TestClient, seeded_data: dict
):
    """Scenario 7: 10 concurrent confirm/dispute calls on the same PENDING_CONFIRM handover -> exactly 1 wins."""
    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"

    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )
    r_tr = client.post(
        "/api/v1/handovers",
        headers=alice_hdrs,
        data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
        files={"file": ("tr.png", png_bytes, "image/png")},
    )
    assert r_tr.status_code == 201
    handover_id = r_tr.json()["data"]["id"]

    def _confirm(idx: int) -> int:
        st = "CONFIRMED" if idx % 2 == 0 else "DISPUTED"
        return client.post(
            f"/api/v1/handovers/{handover_id}/confirm",
            headers=admin_hdrs,
            json={"status": st},
        ).status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(_confirm, range(10)))

    assert statuses.count(200) == 1
    assert statuses.count(409) == 9


@pytest.mark.tc("TC-ASN-06")
def test_concurrent_create_handover_same_device_only_one_succeeds(
    client: TestClient, test_session_factory, seeded_data: dict
):
    """Scenario 8: 20 concurrent POST /handovers by Alice on the same device -> 1 succeeds (201), 19 get 409, no extra assignments."""
    from app.modules.assignments.models import Assignment, HandoverReport

    admin_hdrs = login_headers(client, "admin", "Admin@123456")
    alice_hdrs = login_headers(client, "alice", "User@123456")
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"

    assert (
        client.post(
            "/api/v1/assignments",
            headers=admin_hdrs,
            json={"device_id": seeded_data["dev1_id"], "assigned_to_user_id": seeded_data["alice_id"]},
        ).status_code
        == 201
    )

    def _handover(_i: int) -> int:
        return client.post(
            "/api/v1/handovers",
            headers=alice_hdrs,
            data={"device_id": seeded_data["dev1_id"], "to_user_id": seeded_data["bob_id"], "report_type": "TRANSFER"},
            files={"file": ("tr.png", png_bytes, "image/png")},
        ).status_code

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(_handover, range(20)))

    assert statuses.count(201) == 1
    assert statuses.count(409) == 19

    with test_session_factory() as db:
        assign_count = db.scalar(
            select(func.count()).select_from(Assignment).where(Assignment.device_id == seeded_data["dev1_id"])
        )
        pending_count = db.scalar(
            select(func.count())
            .select_from(HandoverReport)
            .where(
                HandoverReport.device_id == seeded_data["dev1_id"],
                HandoverReport.status == "PENDING_CONFIRM",
            )
        )
        assert assign_count == 2  # 1 initial Admin->Alice + 1 Alice->Bob
        assert pending_count == 1
        assert_handover_assignment_invariants(db)
