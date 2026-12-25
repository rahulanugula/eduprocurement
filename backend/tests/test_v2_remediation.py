from datetime import timedelta

import pytest

from app.core.database import get_db
from app.core.validation import school_today
from tests.conftest import login_headers


def _due(days: int = 5) -> str:
    return (school_today() + timedelta(days=days)).isoformat()


@pytest.mark.asyncio
async def test_v2_pre_approval_zero_and_mixed_uom_metadata(client, isolated_env):
    """BUG-055 & BUG-046: Pre-approval A and O must be 0, mixed-UOM flags has_mixed_uoms=True, HOD deep-link uses ?review=pending."""
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    db = get_db()

    before_prs = await db["purchase_requisitions"].count_documents({})
    res = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _due(7),
        "priority": "Normal",
        "purpose": "Mixed UOM classroom prep",
        "submit_immediately": True,
        "lines": [
            {"item_id": "ITM-00001", "quantity": 2},
            {"item_id": "ITM-KG01", "quantity": 1.5},
        ],
    })
    assert res.status_code == 200, res.text
    req = res.json()
    assert req["approved_qty"] == 0.0
    assert req["outstanding_qty"] == 0.0
    assert req["has_mixed_uoms"] is True
    assert req["line_count"] == 2
    assert set(req["uom_list"]) == {"Ream", "Kg"} or len(req["uom_list"]) == 2
    for line in req["lines"]:
        assert line["approved_qty"] == 0.0
        assert line["outstanding_qty"] == 0.0

    # BUG-046: HOD dashboard action item deep-links to ?review=pending
    hod_dash = await client.get("/api/reports/dashboard", headers=hod_hdrs)
    assert hod_dash.status_code == 200, hod_dash.text
    review_items = [a for a in hod_dash.json().get("action_items", []) if a.get("id") == req["id"]]
    assert review_items and review_items[0]["route"] == "/requirements?review=pending"

    after_prs = await db["purchase_requisitions"].count_documents({})
    assert after_prs == before_prs


@pytest.mark.asyncio
async def test_v2_per_line_hod_review_and_atomic_validation(client, isolated_env):
    """BUG-047: HOD can approve, reduce (with reason), and reject lines independently; invalid payload mutates nothing."""
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")

    res = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _due(7),
        "priority": "Normal",
        "purpose": "Per-line approval test",
        "submit_immediately": True,
        "lines": [
            {"item_id": "ITM-00001", "quantity": 4},
            {"item_id": "ITM-00001", "quantity": 3},
            {"item_id": "ITM-00001", "quantity": 2},
        ],
    })
    assert res.status_code == 200, res.text
    req = res.json()
    l1, l2, l3 = req["lines"]

    # Missing reason for reduced qty -> 400 and no DB mutation
    bad = await client.put(f"/api/requirements/{req['id']}/review", headers=hod_hdrs, json={
        "expected_revision": req["revision"],
        "line_decisions": [
            {"line_id": l1["id"], "decision": "Approve", "approved_qty": 2, "reason": ""},
            {"line_id": l2["id"], "decision": "Approve"},
            {"line_id": l3["id"], "decision": "Reject", "reason": "Not required this term"},
        ],
    })
    assert bad.status_code == 400
    unchanged = (await client.get(f"/api/requirements/{req['id']}", headers=hod_hdrs)).json()
    assert unchanged["status"] == "Submitted"
    assert unchanged["approved_qty"] == 0.0

    # Valid per-line decision
    good = await client.put(f"/api/requirements/{req['id']}/review", headers=hod_hdrs, json={
        "expected_revision": req["revision"],
        "reason": "Reviewed per line",
        "line_decisions": [
            {"line_id": l1["id"], "decision": "Approve", "approved_qty": 2, "reason": "Half qty sufficient"},
            {"line_id": l2["id"], "decision": "Approve", "approved_qty": 3, "reason": "Approved"},
            {"line_id": l3["id"], "decision": "Reject", "reason": "Not required this term"},
        ],
    })
    assert good.status_code == 200, good.text
    updated = good.json()
    by_id = {l["id"]: l for l in updated["lines"]}
    assert by_id[l1["id"]]["approved_qty"] == 2.0
    assert by_id[l1["id"]]["outstanding_qty"] == 2.0
    assert by_id[l1["id"]]["status"] == "Stock Check"
    assert by_id[l2["id"]]["approved_qty"] == 3.0
    assert by_id[l3["id"]]["status"] == "Rejected"
    assert by_id[l3["id"]]["approved_qty"] == 0.0
    assert by_id[l3["id"]]["outstanding_qty"] == 0.0


@pytest.mark.asyncio
async def test_v2_partial_reservation_status_and_catalogue_timestamp(client, isolated_env):
    """BUG-048 & BUG-050: Reserving 1 of 2 is Partially Reserved (not Partially Fulfilled), and catalogue has availability_as_of."""
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    store_hdrs = await login_headers(client, "store@prakriti.edu.in")

    # BUG-050: requester catalogue includes availability_as_of UTC timestamp
    cat = await client.get("/api/inventory/items", headers=req_hdrs)
    assert cat.status_code == 200, cat.text
    items = cat.json()
    assert len(items) > 0
    assert items[0].get("availability_as_of")
    assert "available_qty" not in items[0]

    # BUG-048: Reserve 1 of 2 -> Partially Reserved; reserve remaining 1 -> Stock Reserved
    res = await client.post("/api/requirements", headers=req_hdrs, json={
        "lines": [{"item_id": "ITM-00001", "quantity": 2}],
        "required_by_date": _due(7),
        "submit_immediately": True,
    })
    assert res.status_code == 200, res.text
    req = res.json()
    rev = await client.put(f"/api/requirements/{req['id']}/review", headers=hod_hdrs, json={
        "decision": "Approve",
        "expected_revision": req["revision"],
    })
    assert rev.status_code == 200, rev.text

    r1 = await client.post(f"/api/requirements/{req['id']}/stock-check", headers=store_hdrs, json={
        "store_id": "STR-CENTRAL",
        "line_id": req["lines"][0]["id"],
        "action": "reserve",
        "issue_qty": 1,
        "remarks": "Reserve first unit",
    })
    assert r1.status_code == 200, r1.text
    after_r1 = r1.json()
    assert after_r1["status"] == "Partially Reserved"
    assert after_r1["lines"][0]["status"] == "Partially Reserved"

    r2 = await client.post(f"/api/requirements/{req['id']}/stock-check", headers=store_hdrs, json={
        "store_id": "STR-CENTRAL",
        "line_id": req["lines"][0]["id"],
        "action": "reserve",
        "issue_qty": 1,
        "remarks": "Reserve second unit",
    })
    assert r2.status_code == 200, r2.text
    after_r2 = r2.json()
    assert after_r2["status"] == "Stock Reserved"
    assert after_r2["lines"][0]["status"] == "Stock Reserved"


@pytest.mark.asyncio
async def test_v2_receipt_timeline_entries_and_issue_deeplink(client, isolated_env):
    """BUG-051 & BUG-053: Dashboard receipt action_items include &issue_id= and each receipt appends a distinct timeline entry."""
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    store_hdrs = await login_headers(client, "store@prakriti.edu.in")

    res = await client.post("/api/requirements", headers=req_hdrs, json={
        "lines": [{"item_id": "ITM-00001", "quantity": 2}],
        "required_by_date": _due(7),
        "submit_immediately": True,
    })
    assert res.status_code == 200, res.text
    req = res.json()
    await client.put(f"/api/requirements/{req['id']}/review", headers=hod_hdrs, json={
        "decision": "Approve",
        "expected_revision": req["revision"],
    })
    issue_res = await client.post(f"/api/requirements/{req['id']}/stock-check", headers=store_hdrs, json={
        "store_id": "STR-CENTRAL",
        "line_id": req["lines"][0]["id"],
        "action": "issue",
        "issue_qty": 2,
        "remarks": "Issue both",
    })
    assert issue_res.status_code == 200, issue_res.text
    issue_id = issue_res.json()["issue_ids"][0]

    # BUG-051: requester dashboard action item links directly to &issue_id=...
    dash = await client.get("/api/reports/dashboard", headers=req_hdrs)
    assert dash.status_code == 200
    receipt_items = [a for a in dash.json().get("action_items", []) if a.get("id") == issue_id]
    assert receipt_items and f"issue_id={issue_id}" in receipt_items[0]["route"]

    # BUG-053: receipt acknowledgement appends a distinct timeline entry with receipt_id and issue_id
    ack = await client.post(f"/api/requirements/issues/{issue_id}/receipt", headers=req_hdrs, json={
        "received_qty": 2,
        "accepted_qty": 2,
        "condition": "Good",
        "remarks": "Received in good condition",
    })
    assert ack.status_code == 200, ack.text
    receipt_id = ack.json()["receipt_id"]
    db = get_db()
    detail = await db["requirements"].find_one({"id": req["id"]})
    matching = [t for t in detail.get("timeline", []) if t.get("receipt_id") == receipt_id and t.get("issue_id") == issue_id]
    assert len(matching) == 1
    assert matching[0]["qty"] == 2.0
