"""WP1: RBAC, admin lockdown, report scoping, uploads, PR guard, validation, stable line IDs."""

from datetime import timedelta
import pytest

from app.core.validation import school_today
from tests.conftest import login_headers


def _future(days: int = 7) -> str:
    return (school_today() + timedelta(days=days)).isoformat()


@pytest.mark.asyncio
async def test_wp1_multi_role_scoping_and_safe_response(client, isolated_env):
    multi_hdrs = await login_headers(client, "multi.hod@prakriti.edu.in")
    res = await client.get("/api/requirements", headers=multi_hdrs)
    assert res.status_code == 200
    ids = {r["id"] for r in res.json()}
    # Multi-role Requester + HOD(DEP-SCI, DEP-SPT) sees DEP-SCI requirements (not DEP-IT)
    assert "REQ-2026-00001" in ids
    assert "REQ-2026-00003" not in ids

    # Pure requester sees only own requirements and NO restricted fields
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    own_res = await client.get("/api/requirements", headers=req_hdrs)
    assert own_res.status_code == 200
    for r in own_res.json():
        assert r["requester_id"] == "USR-REQ"
        for forbidden in ("estimated_unit_cost", "estimated_total_cost", "pr_ids", "pr_linked_qty", "preferred_store_id", "reserved_store_id"):
            assert forbidden not in r

    # Same-dept other requester cannot see USR-REQ's requirements
    sci2_hdrs = await login_headers(client, "requester.sci2@prakriti.edu.in")
    assert (await client.get("/api/requirements/REQ-2026-00001", headers=sci2_hdrs)).status_code == 404


@pytest.mark.asyncio
async def test_wp1_admin_endpoints_locked_down(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    for path in (
        "/api/admin/users",
        "/api/admin/configurations",
        "/api/admin/delegations",
        "/api/admin/conflict-of-interest",
        "/api/admin/exceptions",
        "/api/admin/audit-logs",
    ):
        assert (await client.get(path, headers=req_hdrs)).status_code == 403, f"{path} should be 403 for requester"

    # Departments scoped to requester's own department only
    depts_res = await client.get("/api/admin/departments", headers=req_hdrs)
    assert depts_res.status_code == 200
    assert [d["id"] for d in depts_res.json()] == ["DEP-SCI"]

    # Admin still sees all users
    adm_hdrs = await login_headers(client, "admin@prakriti.edu.in")
    assert (await client.get("/api/admin/users", headers=adm_hdrs)).status_code == 200


@pytest.mark.asyncio
async def test_wp1_reports_role_and_scope_authorization(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    assert (await client.get("/api/reports/catalog", headers=req_hdrs)).json() == []
    assert (await client.get("/api/reports/preview/inventory", headers=req_hdrs)).status_code == 403
    assert (await client.get("/api/reports/export/inventory?fmt=excel", headers=req_hdrs)).status_code == 403
    assert (await client.get("/api/reports/export/inventory?fmt=pdf", headers=req_hdrs)).status_code == 403

    # Requester dashboard excludes charts and purchasing KPIs
    dash = (await client.get("/api/reports/dashboard", headers=req_hdrs)).json()
    assert dash["charts"] == {}
    assert "total_procurement_expenditure" not in dash["kpis"]
    assert "pending_prs" not in dash["kpis"]

    # HOD can preview requirements (dept-scoped) & budget-utilization (dept-scoped), NOT inventory valuation or payments
    hod_hdrs = await login_headers(client, "hod@prakriti.edu.in")
    hod_catalog_keys = {r["key"] for r in (await client.get("/api/reports/catalog", headers=hod_hdrs)).json()}
    assert "requirements" in hod_catalog_keys
    assert "inventory" not in hod_catalog_keys
    assert "payments" not in hod_catalog_keys
    assert (await client.get("/api/reports/preview/inventory", headers=hod_hdrs)).status_code == 403
    assert (await client.get("/api/reports/preview/payments", headers=hod_hdrs)).status_code == 403

    hod_req_report = await client.get("/api/reports/preview/requirements", headers=hod_hdrs)
    assert hod_req_report.status_code == 200
    assert all(row[1] in ("Science & Laboratories", "Sports & Athletics") for row in hod_req_report.json()["rows"])

    # Store Manager can preview inventory, scoped to their assigned store
    str_it_hdrs = await login_headers(client, "store.it@prakriti.edu.in")
    inv_report = await client.get("/api/reports/preview/inventory", headers=str_it_hdrs)
    assert inv_report.status_code == 200
    assert (await client.get("/api/reports/preview/payments", headers=str_it_hdrs)).status_code == 403


@pytest.mark.asyncio
async def test_wp1_phase1_pr_disabled_and_legacy_readonly(client, isolated_env):
    db = isolated_env["db"]
    before_prs = await db["purchase_requisitions"].count_documents({})
    adm_hdrs = await login_headers(client, "admin@prakriti.edu.in")
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")

    # Legacy PR records remain readable for authorized roles, denied for requester
    assert (await client.get("/api/requisitions", headers=adm_hdrs)).status_code == 200
    assert (await client.get("/api/requisitions", headers=req_hdrs)).status_code == 403

    # Creating or modifying PRs is strictly blocked in Phase 1
    create_res = await client.post("/api/requisitions", headers=adm_hdrs, json={
        "department_id": "DEP-SCI",
        "department_name": "Science & Laboratories",
        "procurement_category": "Lab Equipment",
        "justification": "Should be blocked in Phase 1",
        "required_delivery_date": _future(14),
        "items": [{"item_name": "Test", "category": "Lab Equipment", "quantity": 1, "estimated_unit_price": 100}],
    })
    assert create_res.status_code == 403

    review_res = await client.put("/api/requisitions/PR-2026-00002/review", headers=adm_hdrs, json={
        "decision": "Approve", "reason": "Blocked in Phase 1",
    })
    assert review_res.status_code == 403
    assert await db["purchase_requisitions"].count_documents({}) == before_prs


@pytest.mark.asyncio
async def test_wp1_upload_validation_and_access_control(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    other_hdrs = await login_headers(client, "requester.it@prakriti.edu.in")

    # Reject empty, spoofed PDF, and disallowed extension
    assert (await client.post("/api/admin/uploads", headers=req_hdrs, files={"file": ("empty.pdf", b"", "application/pdf")})).status_code == 400
    assert (await client.post("/api/admin/uploads", headers=req_hdrs, files={"file": ("fake.pdf", b"not-a-pdf", "application/pdf")})).status_code == 400
    assert (await client.post("/api/admin/uploads", headers=req_hdrs, files={"file": ("bad.exe", b"MZ", "application/octet-stream")})).status_code == 400

    # Valid PDF upload accessible to uploader, denied to unrelated requester
    up = await client.post("/api/admin/uploads", headers=req_hdrs, files={"file": ("notes.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")})
    assert up.status_code == 200
    url = up.json()["url"]
    assert (await client.get(url, headers=req_hdrs)).status_code == 200
    assert (await client.get(url, headers=other_hdrs)).status_code == 404


@pytest.mark.asyncio
async def test_wp1_decimal_uom_date_unicode_and_stable_line_ids(client, isolated_env):
    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")

    # Fractional count UOM rejected
    for bad_qty in (0, -1, 0.01, 1.25, "1e3", "1e100", "abc"):
        res = await client.post("/api/requirements", headers=req_hdrs, json={
            "required_by_date": _future(5),
            "submit_immediately": True,
            "lines": [{"item_id": "ITM-00001", "quantity": bad_qty}],
        })
        assert res.status_code == 400, f"Expected 400 for qty={bad_qty}, got {res.status_code}"

    # Invalid UOM rejected for custom line
    assert (await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "lines": [{"item_name": "Custom Item", "quantity": 1, "unit_of_measurement": "@@@"}],
    })).status_code == 400

    # Past date and far-future date rejected (school-local Asia/Kolkata)
    yesterday = (school_today() - timedelta(days=1)).isoformat()
    assert (await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": yesterday,
        "lines": [{"item_id": "ITM-00001", "quantity": 1}],
    })).status_code == 400
    assert (await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": "2099-12-31",
        "lines": [{"item_id": "ITM-00001", "quantity": 1}],
    })).status_code == 400

    # Symbol-only custom name rejected; Hindi Unicode accepted!
    assert (await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "lines": [{"item_name": "@@@", "quantity": 1, "unit_of_measurement": "Nos"}],
    })).status_code == 400

    # Create multi-line requirement with divisible Kg + Hindi custom item + catalog item overriding spoofed fields
    created = await client.post("/api/requirements", headers=req_hdrs, json={
        "required_by_date": _future(5),
        "submit_immediately": False,
        "lines": [
            {"item_id": "ITM-00004", "item_name": "SPOOFED NAME", "category": "IT Hardware", "item_type": "Service", "unit_of_measurement": "@@@", "quantity": 2},
            {"item_id": "ITM-KG01", "quantity": "2.75"},
            {"item_name": "ड्राइंग शीट A3", "quantity": 5, "unit_of_measurement": "Nos"},
        ],
    })
    assert created.status_code == 200, created.text
    doc = created.json()
    assert len(doc["lines"]) == 3
    # Catalog line derived authoritatively from master, ignoring spoofed values
    assert doc["lines"][0]["item_name"] == "A4 Copier Paper 75 GSM"
    assert doc["lines"][0]["unit_of_measurement"] == "Ream"
    assert doc["lines"][0]["category"] == "Stationery & Classroom"
    # Divisible Kg exact decimal accepted
    assert doc["lines"][1]["quantity"] == 2.75
    # Hindi custom line accepted as Pending Review
    assert doc["lines"][2]["item_name"] == "ड्राइंग शीट A3"
    assert doc["lines"][2]["classification_status"] == "Pending Review"

    # Stable immutable line IDs preserved when removing first line
    l2_id = doc["lines"][1]["id"]
    l3_id = doc["lines"][2]["id"]
    updated = await client.put(f"/api/requirements/{doc['id']}", headers=req_hdrs, json={
        "required_by_date": _future(6),
        "submit_immediately": False,
        "expected_revision": doc["revision"],
        "lines": [
            {"id": l2_id, "item_id": "ITM-KG01", "quantity": "1.25"},
            {"id": l3_id, "item_name": "ड्राइंग शीट A3", "quantity": 5, "unit_of_measurement": "Nos"},
            {"item_id": "ITM-00001", "quantity": 3},
        ],
    })
    assert updated.status_code == 200, updated.text
    new_lines = updated.json()["lines"]
    assert [l["id"] for l in new_lines[:2]] == [l2_id, l3_id]
    assert new_lines[2]["id"].endswith("-L004")  # Monotonic, never collides with deleted L001
    # Requester safe response applied on mutation
    assert "estimated_total_cost" not in updated.json()
    assert "pr_ids" not in updated.json()
