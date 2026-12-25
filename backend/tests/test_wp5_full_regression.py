"""WP5: Comprehensive regression covering downstream RBAC, CAT/DSH, §6.1 mixed multi-line, ACK edge cases, SoD, and zero-PR guarantee."""

from datetime import timedelta
import pytest

from app.core.validation import school_today
from tests.conftest import login_headers


def _future(days: int = 7) -> str:
    return (school_today() + timedelta(days=days)).isoformat()


@pytest.mark.asyncio
async def test_wp5_downstream_erp_endpoints_deny_requester(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    adm_hdrs = await login_headers(client, "admin@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")

    for path in (
        "/api/assets",
        "/api/budgets",
        "/api/budgets/transactions",
        "/api/contracts",
        "/api/invoices",
        "/api/invoices/payments",
        "/api/planning",
        "/api/planning/consolidation",
        "/api/purchase-orders",
        "/api/receiving/grns",
        "/api/sourcing/rfqs",
        "/api/sourcing/quotations",
        "/api/vendors",
    ):
        res = await client.get(path, headers=req_hdrs)
        assert res.status_code == 403, f"Expected 403 for requester on {path}, got {res.status_code}"
        adm_res = await client.get(path, headers=adm_hdrs)
        assert adm_res.status_code == 200, f"Expected 200 for admin on {path}, got {adm_res.status_code}"

    # Unauthenticated and requester blocked on asset QR
    assert (await client.get("/api/assets/AST-IT-00001/qr")).status_code == 401
    assert (await client.get("/api/assets/AST-IT-00001/qr", headers=req_hdrs)).status_code == 403

    # Requester blocked on vendor complaint & planning POST
    assert (await client.post("/api/vendors/VEN-00001/complaints", headers=req_hdrs, json={
        "category": "Delivery Delay", "description": "Unauthorized",
    })).status_code == 403
    assert (await client.post("/api/planning", headers=req_hdrs, json={
        "department_id": "DEP-SCI", "department_name": "Science", "item_name": "Test",
        "category": "Lab", "planned_quantity": 1, "estimated_unit_cost": 100, "justification": "No",
    })).status_code == 403

    # HOD budget listing scoped strictly to assigned departments (DEP-SCI, DEP-SPT)
    hod_budgets = await client.get("/api/budgets", headers=hod_hdrs)
    assert hod_budgets.status_code == 200
    assert all(b["department_id"] in {"DEP-SCI", "DEP-SPT"} for b in hod_budgets.json())
    assert (await client.get("/api/budgets?department_id=DEP-IT", headers=hod_hdrs)).status_code == 403


@pytest.mark.asyncio
async def test_wp5_catalogue_search_trim_privacy_and_zero_stock(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")

    # Trimmed whitespace & case-insensitive match (CAT-001, CAT-003)
    res_trim = await client.get("/api/inventory/items?search=%20%20MARKERS%20%20", headers=req_hdrs)
    assert res_trim.status_code == 200
    names = [i["name"] for i in res_trim.json()]
    assert any("Whiteboard Markers" in n for n in names)

    # Exact item code search (CAT-002)
    res_code = await client.get("/api/inventory/items?search=ITM-00005", headers=req_hdrs)
    assert res_code.status_code == 200
    assert len(res_code.json()) == 1
    assert res_code.json()[0]["id"] == "ITM-00005"

    # Inactive items never exposed to requester
    res_all = await client.get("/api/inventory/items", headers=req_hdrs)
    all_items = res_all.json()
    assert not any(i["id"] == "ITM-INACT" for i in all_items)

    # No restricted operational/valuation/reorder fields leaked (CAT-006, CAT-012)
    forbidden = {"on_hand_qty", "reserved_qty", "quarantine_qty", "damaged_qty", "available_qty",
                 "reorder_level", "unit_cost", "total_valuation", "store_balances", "incoming_po_qty", "open_pr_qty"}
    for item in all_items:
        assert not forbidden.intersection(item.keys()), f"Leaked fields: {forbidden.intersection(item.keys())}"
        assert item["availability"] in {"Available", "Currently Unavailable", "Not Applicable"}

    # Zero-stock item (ITM-00003 laptop) remains requestable (CAT-008)
    laptop = next(i for i in all_items if i["id"] == "ITM-00003")
    assert laptop["availability"] == "Currently Unavailable"
    zero_req = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00003", "quantity": 1}],
    })
    assert zero_req.status_code == 200


@pytest.mark.asyncio
async def test_wp5_mixed_multiline_e2e_and_ack_edge_cases(client, isolated_env):
    db = isolated_env["db"]
    before_prs = await db["purchase_requisitions"].count_documents({})
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    str_hdrs = await login_headers(client, "store@prakriti.edu.in")
    adm_hdrs = await login_headers(client, "admin@prakriti.edu.in")

    # Raise ONE header with 4 distinct lines: Markers (full), Beakers (partial), Microscope (returnable), Custom (unclassified)
    created = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(10),
        "purpose": "Term 2 Science Exhibition",
        "submit_immediately": True,
        "lines": [
            {"item_id": "ITM-00001", "quantity": 5},   # L001: 50 avail in STR-CENTRAL
            {"item_id": "ITM-00002", "quantity": 10},  # L002: 8 avail in STR-SCI
            {"item_id": "ITM-00005", "quantity": 1},   # L003: Returnable, 6 avail in STR-SCI
            {"item_name": "Special UV Lamp", "quantity": 1, "unit_of_measurement": "Nos"},  # L004: Custom
        ],
    })
    assert created.status_code == 200
    req = created.json()
    rid = req["id"]
    l1, l2, l3, l4 = [line["id"] for line in req["lines"]]

    # Blank/whitespace reject reason blocked (APR-007, VAL-028)
    assert (await client.put(f"/api/requirements/{rid}/review", headers=hod_hdrs, json={
        "decision": "Reject", "reason": "   \t\n  ",
    })).status_code == 400

    # Approve -> stock lines go to Stock Check, custom line goes to Pending Classification
    approved = await client.put(f"/api/requirements/{rid}/review", headers=hod_hdrs, json={
        "decision": "Approve", "reason": "",
    })
    assert approved.status_code == 200
    line_status = {l["id"]: l["status"] for l in approved.json()["lines"]}
    assert line_status[l1] == "Stock Check"
    assert line_status[l2] == "Stock Check"
    assert line_status[l3] == "Stock Check"
    assert line_status[l4] == "Pending Classification"

    # Issue 5 Markers (full) and 8 Beakers (partial) and 1 Microscope (returnable)
    i1 = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "line_id": l1, "action": "issue", "issue_qty": 5,
    })
    assert i1.status_code == 200
    i2 = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-SCI", "line_id": l2, "action": "issue", "issue_qty": 8,
    })
    assert i2.status_code == 200
    i3 = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-SCI", "line_id": l3, "action": "issue", "issue_qty": 1, "expected_return_date": _future(20),
    })
    assert i3.status_code == 200
    issue_ids = i3.json()["issue_ids"]
    assert len(issue_ids) == 3

    # Header cannot be Fulfilled/Closed yet
    assert (await client.put(f"/api/requirements/{rid}/close", headers=adm_hdrs)).status_code == 409

    # ACK-003: Explicit 0 received requires discrepancy_type + remarks
    assert (await client.post(f"/api/requirements/issues/{issue_ids[0]}/receipt", headers=req_hdrs, json={
        "received_qty": 0, "accepted_qty": 0, "condition": "Good",
    })).status_code == 400

    # ACK-006: Over-ack rejected
    assert (await client.post(f"/api/requirements/issues/{issue_ids[0]}/receipt", headers=req_hdrs, json={
        "received_qty": 6, "accepted_qty": 6, "condition": "Good",
    })).status_code == 400

    # ACK-007: Fractional Nos receipt rejected
    assert (await client.post(f"/api/requirements/issues/{issue_ids[0]}/receipt", headers=req_hdrs, json={
        "received_qty": 2.5, "accepted_qty": 2.5, "condition": "Good",
    })).status_code == 400

    # ACK-008: Idempotent replay of matching receipt
    ack1 = await client.post(f"/api/requirements/issues/{issue_ids[0]}/receipt", headers=req_hdrs, json={
        "received_qty": 5, "accepted_qty": 5, "condition": "Good", "idempotency_key": "ack-replay-1",
    })
    assert ack1.status_code == 200
    ack1_replay = await client.post(f"/api/requirements/issues/{issue_ids[0]}/receipt", headers=req_hdrs, json={
        "received_qty": 5, "accepted_qty": 5, "condition": "Good", "idempotency_key": "ack-replay-1",
    })
    assert ack1_replay.status_code == 200
    assert ack1.json()["receipt_id"] == ack1_replay.json()["receipt_id"]

    # ACK-004: Damaged item reported on returnable microscope -> accepted 0, disputed 1, stock unchanged
    dmg_ack = await client.post(f"/api/requirements/issues/{issue_ids[2]}/receipt", headers=req_hdrs, json={
        "received_qty": 1, "accepted_qty": 0, "condition": "Damaged",
        "discrepancy_type": "Damaged", "remarks": "Focus knob broken on handover",
    })
    assert dmg_ack.status_code == 200
    assert dmg_ack.json()["stock_changed"] is False
    assert dmg_ack.json()["disputed_qty"] == 1.0

    # Dashboard for requester reflects awaiting_receipt=1 (beakers) & receipt_discrepancies=1 (microscope)
    dash = (await client.get("/api/reports/dashboard", headers=req_hdrs)).json()
    assert dash["kpis"]["awaiting_receipt"] == 1
    assert dash["kpis"]["receipt_discrepancies"] == 1
    assert dash["kpis"]["returnable_custody"] == 1

    # Zero new PRs created throughout the entire workflow
    assert await db["purchase_requisitions"].count_documents({}) == before_prs


@pytest.mark.asyncio
async def test_wp5_sod_release_reservation_and_substitute_validation(client, isolated_env):
    db = isolated_env["db"]
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    str_hdrs = await login_headers(client, "store@prakriti.edu.in")
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")

    # APR-011: HOD cannot self-approve own requirement
    own_hod_req = await client.post("/api/requirements", headers=hod_hdrs, json={
        "department_id": "DEP-SCI",
        "department_name": "Science & Laboratories",
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00001", "quantity": 2}],
    })
    assert own_hod_req.status_code == 200
    assert (await client.put(f"/api/requirements/{own_hod_req.json()['id']}/review", headers=hod_hdrs, json={
        "decision": "Approve", "reason": "Self",
    })).status_code == 403

    # BUG-012: Unapproved substitute item rejected; approved substitute accepted
    req = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00001", "quantity": 5}],
    })
    rid = req.json()["id"]
    await client.put(f"/api/requirements/{rid}/review", headers=hod_hdrs, json={"decision": "Approve", "reason": ""})
    # Reject unrelated item & self-substitution
    assert (await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "propose_substitute", "substitute_item_id": "ITM-00004",
    })).status_code == 400
    assert (await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "propose_substitute", "substitute_item_id": "ITM-00001",
    })).status_code == 400
    # Approved substitute works
    sub_ok = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "propose_substitute", "substitute_item_id": "ITM-SUB01",
    })
    assert sub_ok.status_code == 200

    # Reserve 5 and release 3 via release-reservation
    resv = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "reserve", "issue_qty": 5,
    })
    assert resv.status_code == 200
    rel = await client.post(f"/api/requirements/{rid}/release-reservation", headers=str_hdrs, json={
        "quantity": 3, "reason": "Only 2 needed right now",
    })
    assert rel.status_code == 200
    assert rel.json()["reserved_qty"] == 2.0
    assert (await db["inventory_items"].find_one({"id": "ITM-00001"}))["store_balances"]["STR-CENTRAL"]["reserved"] == 2.0
