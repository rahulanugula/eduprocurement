"""WP2 & WP3: Workflow routing, optimistic lock, cancel/short-close, unified stock, §5.10 receipt, returns, backfill."""

import asyncio
from datetime import timedelta
import pytest

from app.core.validation import school_today
from migrations.phase1_requirement_line_backfill import _plan_backfill, LEGACY_UNVERIFIED
from tests.conftest import login_headers


def _future(days: int = 7) -> str:
    return (school_today() + timedelta(days=days)).isoformat()


@pytest.mark.asyncio
async def test_wp2_service_and_custom_routing_no_regex_fallback(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    adm_hdrs = await login_headers(client, "admin@prakriti.edu.in")

    # Raise Service line as admin/requester and verify routing
    svc_req = await client.post("/api/requirements", headers=adm_hdrs, json={
        "department_id": "DEP-SCI",
        "department_name": "Science & Laboratories",
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_name": "Laptop repair service", "item_type": "Service", "category": "IT Hardware", "quantity": 1, "unit_of_measurement": "Job"}],
    })
    assert svc_req.status_code == 200
    req_id = svc_req.json()["id"]

    reviewed = await client.put(f"/api/requirements/{req_id}/review", headers=hod_hdrs, json={
        "decision": "Approve", "reason": "", "expected_revision": 1,
    })
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "External / Service Pending"

    # Stale revision rejected
    assert (await client.put(f"/api/requirements/{req_id}/review", headers=hod_hdrs, json={
        "decision": "Reject", "reason": "stale", "expected_revision": 1,
    })).status_code == 409

    # Stock check endpoint rejects Service line
    stk = await client.post(f"/api/requirements/{req_id}/stock-check", headers=adm_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "issue", "issue_qty": 1,
    })
    assert stk.status_code == 400

    # Custom line whose text matches a catalogue item name MUST NOT regex-match that item
    custom_req = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_name": "Whiteboard Markers (Assorted)", "quantity": 2, "unit_of_measurement": "Nos"}],
    })
    assert custom_req.status_code == 200
    cid = custom_req.json()["id"]
    c_rev = await client.put(f"/api/requirements/{cid}/review", headers=hod_hdrs, json={"decision": "Approve", "reason": ""})
    assert c_rev.status_code == 200
    assert c_rev.json()["status"] == "Pending Classification"
    c_stk = await client.post(f"/api/requirements/{cid}/stock-check", headers=adm_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "issue", "issue_qty": 2,
    })
    assert c_stk.status_code == 200
    assert c_stk.json()["status"] == "Pending Classification"


@pytest.mark.asyncio
async def test_wp2_cancel_releases_reservation_and_short_close_remainder(client, isolated_env):
    db = isolated_env["db"]
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    str_hdrs = await login_headers(client, "store@prakriti.edu.in")

    # Create & approve 10 markers
    created = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00001", "quantity": 10}],
    })
    rid = created.json()["id"]
    await client.put(f"/api/requirements/{rid}/review", headers=hod_hdrs, json={"decision": "Approve", "reason": ""})

    # Reserve 6 markers
    resv = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "reserve", "issue_qty": 6,
    })
    assert resv.status_code == 200
    item_after_res = await db["inventory_items"].find_one({"id": "ITM-00001"})
    assert item_after_res["store_balances"]["STR-CENTRAL"]["reserved"] == 6.0

    # Requester cancels -> reservation released atomically
    cancelled = await client.post(f"/api/requirements/{rid}/cancel", headers=req_hdrs, json={"reason": "Event postponed"})
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "Cancelled"
    item_after_cancel = await db["inventory_items"].find_one({"id": "ITM-00001"})
    assert item_after_cancel["store_balances"]["STR-CENTRAL"]["reserved"] == 0.0

    # Short-close remainder after partial issue
    created2 = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00002", "quantity": 12}],  # only 8 in STR-SCI
    })
    rid2 = created2.json()["id"]
    await client.put(f"/api/requirements/{rid2}/review", headers=hod_hdrs, json={"decision": "Approve", "reason": ""})
    # Excess issue rejected (NO silent capping!)
    assert (await client.post(f"/api/requirements/{rid2}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-SCI", "action": "issue", "issue_qty": 12,
    })).status_code == 409
    # Confirmed partial issue of 8
    iss = await client.post(f"/api/requirements/{rid2}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-SCI", "action": "issue", "issue_qty": 8,
    })
    assert iss.status_code == 200
    assert iss.json()["outstanding_qty"] == 4.0
    # Short-close remaining 4
    sc = await client.post(f"/api/requirements/{rid2}/short-close", headers=hod_hdrs, json={
        "reason": "Balance no longer needed",
    })
    assert sc.status_code == 200
    assert sc.json()["outstanding_qty"] == 0.0
    assert sc.json()["short_closed_qty"] == 4.0
    # Cannot close while issued 8 is still awaiting acknowledgement
    adm_hdrs = await login_headers(client, "admin@prakriti.edu.in")
    assert (await client.put(f"/api/requirements/{rid2}/close", headers=adm_hdrs)).status_code == 409


@pytest.mark.asyncio
async def test_wp3_receipt_ack_discrepancy_reversal_and_closure_gate(client, isolated_env):
    db = isolated_env["db"]
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    str_hdrs = await login_headers(client, "store@prakriti.edu.in")
    adm_hdrs = await login_headers(client, "admin@prakriti.edu.in")

    # Happy path with reserve -> handover -> idempotent receipt ack (no extra stock move!)
    created = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00001", "quantity": 10}],
    })
    rid = created.json()["id"]
    await client.put(f"/api/requirements/{rid}/review", headers=hod_hdrs, json={"decision": "Approve", "reason": ""})
    await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "reserve", "issue_qty": 10,
    })
    ho = await client.post(f"/api/requirements/{rid}/issue-reserved", headers=str_hdrs, json={
        "issue_qty": 10, "handover_condition": "Good", "idempotency_key": "ho-key-1",
    })
    assert ho.status_code == 200
    ho_replay = await client.post(f"/api/requirements/{rid}/issue-reserved", headers=str_hdrs, json={
        "issue_qty": 10, "handover_condition": "Good", "idempotency_key": "ho-key-1",
    })
    assert ho_replay.status_code == 200
    assert ho.json()["issue_ids"] == ho_replay.json()["issue_ids"]
    issue_id = ho.json()["issue_ids"][0]
    assert ho.json()["status"] == "Issued - Awaiting Acknowledgement"

    # Durable issue record exists and ledger deducted once (50 -> 40)
    item = await db["inventory_items"].find_one({"id": "ITM-00001"})
    assert item["store_balances"]["STR-CENTRAL"]["on_hand"] == 40.0
    assert item["store_balances"]["STR-CENTRAL"]["reserved"] == 0.0
    assert await db["stock_issues"].find_one({"id": issue_id}) is not None

    # Issuer cannot acknowledge on behalf of recipient
    assert (await client.post(f"/api/requirements/issues/{issue_id}/receipt", headers=str_hdrs, json={
        "received_qty": 10, "accepted_qty": 10, "condition": "Good",
    })).status_code == 403

    # Requester reports shortage: received 8, accepted 8, disputed 2
    disc_res = await client.post(f"/api/requirements/issues/{issue_id}/receipt", headers=req_hdrs, json={
        "received_qty": 8, "accepted_qty": 8, "condition": "Good",
        "discrepancy_type": "Shortage", "remarks": "2 markers missing in bundle",
    })
    assert disc_res.status_code == 200
    assert disc_res.json()["stock_changed"] is False
    assert disc_res.json()["acknowledged_qty"] == 8.0
    assert disc_res.json()["disputed_qty"] == 2.0

    # Stock MUST remain 40 on discrepancy report
    assert (await db["inventory_items"].find_one({"id": "ITM-00001"}))["store_balances"]["STR-CENTRAL"]["on_hand"] == 40.0
    # Closure blocked while disputed
    assert (await client.put(f"/api/requirements/{rid}/close", headers=adm_hdrs)).status_code == 409

    # Store Manager cannot post corrective stock reversal
    assert (await client.put(f"/api/requirements/issues/{issue_id}/discrepancy", headers=str_hdrs, json={
        "action": "resolve_corrective_reversal", "quantity": 2, "remarks": "Not authorized",
    })).status_code == 403

    # Admin posts authorized corrective reversal of 2 -> H=42, I=8, D=0, O=2
    rev = await client.put(f"/api/requirements/issues/{issue_id}/discrepancy", headers=adm_hdrs, json={
        "action": "resolve_corrective_reversal", "quantity": 2, "remarks": "2 markers verified retained on shelf", "evidence_ref": "CAM-01",
    })
    assert rev.status_code == 200
    assert rev.json()["stock_changed"] is True
    assert rev.json()["reversal_txn_id"].startswith("STK-")
    assert (await db["inventory_items"].find_one({"id": "ITM-00001"}))["store_balances"]["STR-CENTRAL"]["on_hand"] == 42.0

    # Reissue remaining 2 -> H=40, I=10, P=2 -> recipient confirms -> Fulfilled -> Closed
    reissue = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "issue", "issue_qty": 2, "remarks": "Re-handed over remaining 2",
    })
    assert reissue.status_code == 200
    issue_id_2 = [i for i in reissue.json()["issue_ids"] if i != issue_id][0]
    ack2 = await client.post(f"/api/requirements/issues/{issue_id_2}/receipt", headers=req_hdrs, json={
        "received_qty": 2, "accepted_qty": 2, "condition": "Good",
    })
    assert ack2.status_code == 200
    assert ack2.json()["status"] == "Acknowledged"
    assert ack2.json()["stock_changed"] is False

    # Stock is 40, requirement is Fulfilled, closure now succeeds!
    assert (await db["inventory_items"].find_one({"id": "ITM-00001"}))["store_balances"]["STR-CENTRAL"]["on_hand"] == 40.0
    req_after = (await client.get(f"/api/requirements/{rid}", headers=adm_hdrs)).json()
    assert req_after["status"] == "Fulfilled"
    closed = await client.put(f"/api/requirements/{rid}/close", headers=adm_hdrs)
    assert closed.status_code == 200
    assert closed.json()["status"] == "Closed"


@pytest.mark.asyncio
async def test_wp3_return_damaged_increases_on_hand_and_quarantine(client, isolated_env):
    db = isolated_env["db"]
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    str_hdrs = await login_headers(client, "store@prakriti.edu.in")

    # Issue 2 returnable microscopes (STR-SCI starts with H=6, Q=0, B=0, Avail=6)
    created = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00005", "quantity": 2}],
    })
    rid = created.json()["id"]
    await client.put(f"/api/requirements/{rid}/review", headers=hod_hdrs, json={"decision": "Approve", "reason": ""})
    iss = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-SCI", "action": "issue", "issue_qty": 2, "expected_return_date": _future(14),
    })
    issue_id = iss.json()["issue_ids"][0]
    bal_after_issue = (await db["inventory_items"].find_one({"id": "ITM-00005"}))["store_balances"]["STR-SCI"]
    assert bal_after_issue["on_hand"] == 4.0

    # Return 1 Good -> H=5, B=0, Avail=5
    r_good = await client.post("/api/inventory/return", headers=str_hdrs, json={
        "reference_issue_id": issue_id, "item_id": "ITM-00005", "store_id": "STR-SCI",
        "quantity": 1, "condition": "Good", "returned_by": "Ananya Sharma", "remarks": "Returned clean",
    })
    assert r_good.status_code == 200
    b1 = (await db["inventory_items"].find_one({"id": "ITM-00005"}))["store_balances"]["STR-SCI"]
    assert b1["on_hand"] == 5.0 and b1["quarantine"] == 0.0

    # Return 1 Damaged -> H=6, B/quarantine=1, Avail stays 5!
    r_dmg = await client.post("/api/inventory/return", headers=str_hdrs, json={
        "reference_issue_id": issue_id, "item_id": "ITM-00005", "store_id": "STR-SCI",
        "quantity": 1, "condition": "Damaged", "returned_by": "Ananya Sharma", "remarks": "Cracked eyepiece",
    })
    assert r_dmg.status_code == 200
    b2 = (await db["inventory_items"].find_one({"id": "ITM-00005"}))["store_balances"]["STR-SCI"]
    assert b2["on_hand"] == 6.0 and b2["quarantine"] == 1.0 and b2["damaged"] == 1.0
    item_totals = await db["inventory_items"].find_one({"id": "ITM-00005"})
    assert item_totals["available_qty"] == 5.0

    # Over-return rejected
    assert (await client.post("/api/inventory/return", headers=str_hdrs, json={
        "reference_issue_id": issue_id, "item_id": "ITM-00005", "store_id": "STR-SCI",
        "quantity": 1, "condition": "Good", "returned_by": "Ananya Sharma", "remarks": "Duplicate",
    })).status_code == 409


@pytest.mark.asyncio
async def test_wp3_alternate_recipient_and_backfill_legacy_unverified(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    alt_hdrs = await login_headers(client, "requester.sci2@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    str_hdrs = await login_headers(client, "store@prakriti.edu.in")

    created = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": True,
        "lines": [{"item_id": "ITM-00001", "quantity": 4}],
    })
    rid = created.json()["id"]
    await client.put(f"/api/requirements/{rid}/review", headers=hod_hdrs, json={"decision": "Approve", "reason": ""})
    iss = await client.post(f"/api/requirements/{rid}/stock-check", headers=str_hdrs, json={
        "store_id": "STR-CENTRAL", "action": "issue", "issue_qty": 4,
        "alternate_recipient_id": "USR-REQ-SCI2",
        "alternate_recipient_auth_note": "Authorized lab colleague collecting on behalf",
    })
    assert iss.status_code == 200
    issue_id = iss.json()["issue_ids"][0]

    # Original requester cannot ack when alternate recipient is designated
    assert (await client.post(f"/api/requirements/issues/{issue_id}/receipt", headers=req_hdrs, json={
        "received_qty": 4, "accepted_qty": 4, "condition": "Good",
    })).status_code == 403

    # Alternate authorized recipient confirms receipt cleanly
    ack = await client.post(f"/api/requirements/issues/{issue_id}/receipt", headers=alt_hdrs, json={
        "received_qty": 4, "accepted_qty": 4, "condition": "Good",
    })
    assert ack.status_code == 200
    assert ack.json()["status"] == "Acknowledged"

    # Backfill migration marks legacy unverified issues without inventing acknowledgements
    req_updates, iss_updates, exceptions = _plan_backfill(
        [{"id": "REQ-OLD", "item_name": "Chalk", "quantity": 5, "issued_qty": 5, "outstanding_qty": 0, "status": "Fulfilled"}],
        [{"id": "ISS-OLD", "reference_type": "Requirement", "reference_id": "REQ-OLD", "quantity": 5}],
    )
    assert len(req_updates) == 1
    assert req_updates[0]["receipt_status"] == LEGACY_UNVERIFIED
    assert req_updates[0]["lines"][0]["id"] == "REQ-OLD-L001"
    assert len(iss_updates) == 1
    assert iss_updates[0]["receipt_status"] == LEGACY_UNVERIFIED
    assert iss_updates[0]["requirement_line_id"] == "REQ-OLD-L001"
    assert exceptions == []
