from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.core.audit import get_config_value
from app.core.database import get_db
from app.core.security import get_current_user, get_effective_roles, is_requester
from app.routers.contracts import _enrich_contract_expiry
from app.routers.inventory import _recompute_item_totals
from app.utils.exports import generate_excel_report, generate_pdf_report

router = APIRouter(prefix="/api/reports", tags=["Dashboard, MIS & Reports"])

REPORT_CATALOG = [
    {"key": "requirements", "name": "Requirement Report", "module": "Requirements"},
    {"key": "requisitions", "name": "Purchase Requisition (PR) Report", "module": "Purchase Requisitions"},
    {"key": "rfqs", "name": "RFQ & Sourcing Report", "module": "RFQ & Quotations"},
    {"key": "vendor-comparison", "name": "Vendor Comparison Statement Report", "module": "RFQ & Quotations"},
    {"key": "purchase-orders", "name": "Purchase Order (PO) Report", "module": "Purchase Orders"},
    {"key": "grns", "name": "Goods Receipt Note (GRN) Report", "module": "Receiving & GRN"},
    {"key": "inventory", "name": "Inventory Valuation & Stock Report", "module": "Inventory & Stores"},
    {"key": "stock-movements", "name": "Stock Movement Ledger Report", "module": "Inventory & Stores"},
    {"key": "invoices", "name": "Vendor Invoice & 3-Way Match Report", "module": "Invoices & Payments"},
    {"key": "payments", "name": "Payment Settlement Report", "module": "Invoices & Payments"},
    {"key": "department-expenditure", "name": "Department Expenditure Report", "module": "Budgets"},
    {"key": "budget-utilization", "name": "Budget Utilization Report", "module": "Budgets"},
    {"key": "vendor-performance", "name": "Vendor Performance Scorecard Report", "module": "Vendors"},
    {"key": "asset-register", "name": "Fixed Asset Register", "module": "Fixed Assets"},
    {"key": "contract-expiry", "name": "Contract & AMC Expiry Report", "module": "Contracts & AMC"},
    {"key": "audit-report", "name": "Governance & Audit Trail Report", "module": "Governance & Audit"},
]


@router.get("/catalog")
async def get_report_catalog(current_user: Dict[str, Any] = Depends(get_current_user)):
    if is_requester(current_user):
        return []
    return REPORT_CATALOG


@router.get("/dashboard")
async def get_dashboard_data(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    if is_requester(current_user) and not set(get_effective_roles(current_user)).intersection({"System Administrator", "Management/Admin", "Principal"}):
        own = await db["requirements"].find({"requester_id": current_user["id"]}).to_list(1000)
        own_req_ids = [req["id"] for req in own]
        issues = await db["stock_issues"].find({"reference_type": "Requirement", "reference_id": {"$in": own_req_ids}}).to_list(500) if own_req_ids else []
        awaiting_receipt = sum(1 for issue in issues if issue.get("receipt_status") != "Acknowledged")
        returned = sum(1 for req in own if req.get("status") == "Returned for Modification")
        pending = sum(1 for req in own if req.get("status") in {"Submitted", "Under Review"})
        ready = sum(1 for req in own if req.get("status") == "Stock Reserved")
        action_items = []
        for req in own:
            if req.get("status") == "Returned for Modification":
                action_items.append({"type": "Action Required", "id": req["id"], "title": "Returned for correction", "route": f"/requirements?status=Returned%20for%20Modification"})
        return {
            "kpis": {"total_requirements": len(own), "pending_approvals": pending,
                     "returned_for_modification": returned, "ready_for_collection": ready,
                     "awaiting_receipt": awaiting_receipt,
                     "receipt_discrepancies": sum(1 for issue in issues if issue.get("receipt_status") == "Discrepancy - Under Review")},
            "charts": {}, "action_items": action_items[:12],
        }
    reqs = await db["requirements"].find({}).to_list(1000)
    prs = await db["purchase_requisitions"].find({}).to_list(1000)
    rfqs = await db["rfqs"].find({}).to_list(1000)
    pos = await db["purchase_orders"].find({}).to_list(1000)
    grns = await db["goods_receipts"].find({}).to_list(1000)
    items = await db["inventory_items"].find({}).to_list(1000)
    budgets = await db["budgets"].find({}).to_list(500)
    invoices = await db["invoices"].find({}).to_list(1000)
    payments = await db["payments"].find({}).to_list(1000)
    vendors = await db["vendors"].find({}).to_list(500)
    contracts = await db["contracts"].find({}).to_list(500)
    assets = await db["fixed_assets"].find({}).to_list(1000)
    exceptions = await db["exceptions"].find({}).to_list(500)

    alert_cfg = await get_config_value("alert_lead_days", {"contract_expiry_warning_days": 60})
    lead_days = int(alert_cfg.get("contract_expiry_warning_days", 60))

    total_reqs = len(reqs)
    pending_req_approvals = sum(1 for r in reqs if r["status"] in ("Submitted", "Under Review"))
    pending_pr_approvals = sum(1 for p in prs if p["status"] == "Submitted")
    pending_po_approvals = sum(1 for p in pos if p["status"] == "Pending Approval")
    pending_sel_approvals = sum(1 for r in rfqs if r.get("selection_status") == "Pending Approval")
    pending_pay_approvals = sum(1 for p in payments if p["status"] == "Pending Approval")
    pending_exc_approvals = sum(1 for e in exceptions if e.get("status") == "Pending Approval")

    approved_reqs = sum(1 for r in reqs if r["status"] in ("Approved", "Stock Check", "Stock Reserved", "Partially Fulfilled", "Fulfilled", "Procurement Required", "Closed"))
    pending_prs = sum(1 for p in prs if p["status"] in ("Draft", "Submitted", "Approved"))
    active_rfqs = sum(1 for r in rfqs if r["status"] in ("Open", "Technical Evaluation", "Comparative Statement Ready", "Selection Pending Approval"))
    pending_pos = sum(1 for p in pos if p["status"] in ("Pending Approval", "Issued", "Vendor Acknowledged", "Partially Delivered", "On Hold"))
    goods_awaiting_receipt = sum(1 for p in pos if p["status"] in ("Issued", "Vendor Acknowledged", "Partially Delivered"))
    grns_pending_inspection = sum(1 for g in grns if g["status"] == "Pending Inspection")

    low_stock_alerts = 0
    inv_avail_chart: List[Dict[str, Any]] = []
    for it in items:
        _recompute_item_totals(it)
        if it.get("is_stockable", True) and it["available_qty"] <= float(it.get("reorder_level", 0)):
            low_stock_alerts += 1
        if it.get("is_stockable", True):
            inv_avail_chart.append({
                "name": it["name"][:18],
                "available": it["available_qty"],
                "reserved": it["reserved_qty"],
                "reorder_level": float(it.get("reorder_level", 0)),
            })
    inv_avail_chart = inv_avail_chart[:8]

    total_approved_budget = sum(float(b.get("approved_budget", 0)) for b in budgets)
    total_reserved_budget = sum(float(b.get("reserved_budget", 0)) for b in budgets)
    total_committed_budget = sum(float(b.get("committed_expenditure", 0)) for b in budgets)
    total_actual_budget = sum(float(b.get("actual_expenditure", 0)) for b in budgets)
    total_procurement_expenditure = round(sum(float(po.get("total_amount", 0)) for po in pos if po["status"] not in ("Cancelled",)), 2)
    budget_utilization_pct = round(
        ((total_reserved_budget + total_committed_budget + total_actual_budget) / total_approved_budget * 100), 1
    ) if total_approved_budget > 0 else 0.0

    pending_vendor_invoices = sum(1 for i in invoices if i["status"] not in ("Paid", "Cancelled", "Rejected"))
    invoice_exceptions = sum(1 for i in invoices if i["status"] == "On Hold — Match Exception")

    expiring_contracts = 0
    for c in contracts:
        _enrich_contract_expiry(c, lead_days)
        if c["expiring_soon"] or c["is_expired"]:
            expiring_contracts += 1

    # Charts: Monthly Procurement Expenditure
    monthly_map: Dict[str, float] = {}
    for po in pos:
        if po["status"] == "Cancelled":
            continue
        m = str(po.get("po_date") or po.get("created_at", ""))[:7]
        if m:
            monthly_map[m] = round(monthly_map.get(m, 0.0) + float(po.get("total_amount", 0)), 2)
    monthly_expenditure = [{"month": k, "spend": v} for k, v in sorted(monthly_map.items())]

    # Department-wise spending
    dept_map: Dict[str, Dict[str, float]] = {}
    for b in budgets:
        dn = b["department_name"]
        if dn not in dept_map:
            dept_map[dn] = {"department": dn, "approved": 0.0, "committed_and_actual": 0.0}
        dept_map[dn]["approved"] = round(dept_map[dn]["approved"] + float(b.get("approved_budget", 0)), 2)
        dept_map[dn]["committed_and_actual"] = round(
            dept_map[dn]["committed_and_actual"] + float(b.get("committed_expenditure", 0)) + float(b.get("actual_expenditure", 0)), 2
        )
    department_spending = list(dept_map.values())

    # Category-wise procurement
    cat_map: Dict[str, float] = {}
    for pr in prs:
        if pr["status"] in ("Rejected", "Cancelled"):
            continue
        c_name = pr.get("procurement_category", "General")
        cat_map[c_name] = round(cat_map.get(c_name, 0.0) + float(pr.get("total_estimated_value", 0)), 2)
    category_procurement = [{"category": k, "value": v} for k, v in cat_map.items()]

    # Vendor performance
    vendor_performance = [
        {
            "vendor": v["company_name"][:18],
            "otd": float((v.get("performance_metrics") or {}).get("on_time_delivery_pct", 100)),
            "quality": float((v.get("performance_metrics") or {}).get("quality_acceptance_pct", 100)),
            "rating": float((v.get("performance_metrics") or {}).get("rating", 4.0)),
        }
        for v in vendors[:7]
    ]

    # Planned vs Unplanned
    planned_val = round(sum(float(p.get("total_estimated_value", 0)) for p in prs if p.get("is_planned") and p["status"] not in ("Rejected", "Cancelled")), 2)
    unplanned_val = round(sum(float(p.get("total_estimated_value", 0)) for p in prs if not p.get("is_planned") and p["status"] not in ("Rejected", "Cancelled")), 2)
    planned_vs_unplanned = [
        {"name": "Planned (APP)", "value": planned_val, "count": sum(1 for p in prs if p.get("is_planned"))},
        {"name": "Unplanned / Ad-Hoc", "value": unplanned_val, "count": sum(1 for p in prs if not p.get("is_planned"))},
    ]

    # Actionable Queue based on user's role
    roles = set(get_effective_roles(current_user))
    action_items: List[Dict[str, Any]] = []
    if roles.intersection({"Department Head (HOD)", "Principal", "Management/Admin", "System Administrator"}):
        for r in reqs:
            if r["status"] in ("Submitted", "Under Review"):
                action_items.append({"type": "Requirement Review", "id": r["id"], "title": f"{r['item_name']} ({r['department_name']})", "route": "/requirements", "severity": "info"})
    if roles.intersection({"Store Manager", "System Administrator"}):
        for r in reqs:
            if r["status"] == "Stock Check":
                action_items.append({"type": "Mandatory Stock Check", "id": r["id"], "title": f"{r['item_name']} x {r['quantity']}", "route": "/requirements", "severity": "warning"})
    if roles.intersection({"Finance Officer", "Principal", "Management/Admin", "System Administrator"}):
        for p in prs:
            if p["status"] == "Submitted":
                action_items.append({"type": "PR Budget & Approval", "id": p["id"], "title": f"{p['department_name']} — ₹{p['total_estimated_value']:,.0f}", "route": "/requisitions", "severity": "warning"})
        for po in pos:
            if po["status"] == "Pending Approval":
                action_items.append({"type": "PO Approval", "id": po["id"], "title": f"{po['vendor_name']} — ₹{po['total_amount']:,.0f}", "route": "/purchase-orders", "severity": "info"})
        for py in payments:
            if py["status"] == "Pending Approval":
                action_items.append({"type": "Payment Authorization", "id": py["id"], "title": f"{py['vendor_name']} — ₹{py['amount']:,.0f}", "route": "/invoices", "severity": "urgent"})

    return {
        "kpis": {
            "total_requirements": total_reqs,
            "pending_approvals": pending_req_approvals + pending_pr_approvals + pending_po_approvals + pending_sel_approvals + pending_pay_approvals + pending_exc_approvals,
            "approved_requirements": approved_reqs,
            "pending_prs": pending_prs,
            "active_rfqs": active_rfqs,
            "pending_pos": pending_pos,
            "goods_awaiting_receipt": goods_awaiting_receipt,
            "grns_pending_inspection": grns_pending_inspection,
            "low_stock_alerts": low_stock_alerts,
            "total_procurement_expenditure": total_procurement_expenditure,
            "budget_utilization_pct": budget_utilization_pct,
            "total_approved_budget": round(total_approved_budget, 2),
            "pending_vendor_invoices": pending_vendor_invoices,
            "invoice_exceptions": invoice_exceptions,
            "contracts_expiring_soon": expiring_contracts,
            "total_assets": len(assets),
            "open_exceptions": pending_exc_approvals,
        },
        "charts": {
            "monthly_expenditure": monthly_expenditure,
            "department_spending": department_spending,
            "category_procurement": category_procurement,
            "vendor_performance": vendor_performance,
            "inventory_availability": inv_avail_chart,
            "planned_vs_unplanned": planned_vs_unplanned,
        },
        "action_items": action_items[:12],
    }


async def _build_report_dataset(report_key: str) -> Tuple[str, List[str], List[List[Any]]]:
    db = get_db()
    if report_key == "requirements":
        docs = await db["requirements"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "Requirement Report",
            ["Req ID", "Department", "Requester", "Item", "Category", "Qty", "Issued", "Outstanding", "Priority", "Status"],
            [[d["id"], d["department_name"], d["requester_name"], d["item_name"], d["category"], d["quantity"], d.get("issued_qty", 0), d.get("outstanding_qty", 0), d["priority"], d["status"]] for d in docs],
        )
    if report_key == "requisitions":
        docs = await db["purchase_requisitions"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "Purchase Requisition Report",
            ["PR ID", "Requirements", "Department", "Category", "Route", "Est. Value (INR)", "Budget Status", "Status"],
            [[d["id"], ", ".join(d.get("requirement_ids", [])), d["department_name"], d["procurement_category"], d["procurement_route"], d["total_estimated_value"], d["budget_status"], d["status"]] for d in docs],
        )
    if report_key == "rfqs":
        docs = await db["rfqs"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "RFQ Report",
            ["RFQ ID", "Title", "Type", "PR Refs", "Vendors Invited", "Deadline", "Selected Vendor", "Status"],
            [[d["id"], d["title"], d["rfq_type"], ", ".join(d.get("pr_ids", [])), len(d.get("invited_vendors", [])), d["submission_deadline"], d.get("selected_vendor_name") or "-", d["status"]] for d in docs],
        )
    if report_key == "vendor-comparison":
        docs = await db["quotations"].find({"is_latest": True}).sort("rfq_id", -1).to_list(1000)
        return (
            "Vendor Comparison Report",
            ["RFQ ID", "Quotation ID", "Vendor", "Stage/Ver", "Landed Cost (INR)", "Delivery (Days)", "Warranty", "Tech Compliant", "Status"],
            [[d["rfq_id"], d["id"], d["vendor_name"], f"{d['quote_stage']} V{d['version']}", d["total_landed_cost"], d["delivery_days"], d["warranty_terms"], d.get("is_technically_compliant"), d["status"]] for d in docs],
        )
    if report_key == "purchase-orders":
        docs = await db["purchase_orders"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "Purchase Order Report",
            ["PO ID", "Version", "Vendor", "Department", "PO Date", "Expected Delivery", "Total (INR)", "Received Val", "Status"],
            [[d["id"], f"V{d.get('version', 1)}", d["vendor_name"], d["department_name"], d["po_date"], d["expected_delivery_date"], d["total_amount"], d.get("received_value", 0), d["status"]] for d in docs],
        )
    if report_key == "grns":
        docs = await db["goods_receipts"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "Goods Receipt Note (GRN) Report",
            ["GRN ID", "Type", "PO ID", "Vendor", "Received Date", "Received By", "Status"],
            [[d["id"], d["receipt_type"], d["po_id"], d["vendor_name"], d["received_date"], d["received_by_name"], d["status"]] for d in docs],
        )
    if report_key == "inventory":
        docs = await db["inventory_items"].find({}).sort("name", 1).to_list(1000)
        rows = []
        for d in docs:
            _recompute_item_totals(d)
            rows.append([d["item_code"], d["name"], d["category"], d["item_type"], d["on_hand_qty"], d["reserved_qty"], d["quarantine_qty"], d["available_qty"], d["reorder_level"], d["total_valuation"]])
        return ("Inventory Report", ["Code", "Item Name", "Category", "Type", "On Hand", "Reserved", "Quarantine", "Available", "Reorder Lvl", "Valuation (INR)"], rows)
    if report_key == "stock-movements":
        docs = await db["stock_transactions"].find({}).sort("timestamp", -1).to_list(1000)
        return (
            "Stock Movement Report",
            ["Txn ID", "Timestamp", "Item", "Store", "Type", "Qty", "Ref Type", "Ref ID", "Actor"],
            [[d["id"], d["timestamp"][:19], d["item_name"], d["store_id"], d["txn_type"], d["quantity"], d["reference_type"], d["reference_id"], d["performed_by_name"]] for d in docs],
        )
    if report_key == "invoices":
        docs = await db["invoices"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "Vendor Invoice Report",
            ["Invoice ID", "Vendor Inv #", "Vendor", "PO ID", "Gross (INR)", "Payable (INR)", "Paid (INR)", "3-Way Match", "Status"],
            [[d["id"], d["vendor_invoice_number"], d["vendor_name"], d["po_id"], d["gross_amount"], d["payable_amount"], d.get("paid_amount", 0), "Passed" if (d.get("three_way_match") or {}).get("matched") else "Exception", d["status"]] for d in docs],
        )
    if report_key == "payments":
        docs = await db["payments"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "Payment Report",
            ["Payment ID", "Invoice ID", "Vendor", "Amount (INR)", "Mode", "Bank Ref", "Settlement Date", "Status"],
            [[d["id"], d["invoice_id"], d["vendor_name"], d["amount"], d["payment_mode"], d.get("bank_reference_number") or "-", d.get("settlement_date") or "-", d["status"]] for d in docs],
        )
    if report_key in ("department-expenditure", "budget-utilization"):
        docs = await db["budgets"].find({}).sort("department_name", 1).to_list(500)
        title = "Department Expenditure Report" if report_key == "department-expenditure" else "Budget Utilization Report"
        return (
            title,
            ["Budget Code", "FY", "Department", "Category", "Approved", "Reserved", "Committed", "Actual", "Available", "Util %"],
            [[d["budget_code"], d["fiscal_year"], d["department_name"], d["category"], d["approved_budget"], d["reserved_budget"], d["committed_expenditure"], d["actual_expenditure"], d["available_budget"], f"{d.get('utilization_pct', 0)}%"] for d in docs],
        )
    if report_key == "vendor-performance":
        docs = await db["vendors"].find({}).sort("company_name", 1).to_list(500)
        return (
            "Vendor Performance Report",
            ["Vendor ID", "Company Name", "Status", "AVL", "Orders", "OTD %", "Quality %", "Rating", "Complaints"],
            [[d["id"], d["company_name"], d["approval_status"], "Yes" if d.get("avl_listed") else "No", (d.get("performance_metrics") or {}).get("total_orders", 0), (d.get("performance_metrics") or {}).get("on_time_delivery_pct", 100), (d.get("performance_metrics") or {}).get("quality_acceptance_pct", 100), (d.get("performance_metrics") or {}).get("rating", 4.0), (d.get("performance_metrics") or {}).get("complaints_count", 0)] for d in docs],
        )
    if report_key == "asset-register":
        docs = await db["fixed_assets"].find({}).sort("created_at", -1).to_list(1000)
        return (
            "Fixed Asset Register",
            ["Asset Tag", "Asset Name", "Category", "Serial No", "Department", "Location", "Custodian", "Cost (INR)", "Warranty Exp", "Status"],
            [[d["asset_tag"], d["asset_name"], d["category"], d["serial_number"], d["department_name"], d["location"], d["custodian_name"], d["purchase_cost"], d.get("warranty_expiry_date") or "-", d["status"]] for d in docs],
        )
    if report_key == "contract-expiry":
        docs = await db["contracts"].find({}).sort("expiry_date", 1).to_list(500)
        rows = []
        for d in docs:
            _enrich_contract_expiry(d)
            rows.append([d["id"], d["title"], d["contract_type"], d["vendor_name"], d["start_date"], d["expiry_date"], d["days_to_expiry"], d["contract_amount"], d["contract_owner_name"], d["status"]])
        return ("Contract Expiry Report", ["Contract ID", "Title", "Type", "Vendor", "Start Date", "Expiry Date", "Days Left", "Amount (INR)", "Owner", "Status"], rows)
    if report_key == "audit-report":
        docs = await db["audit_logs"].find({}).sort("timestamp", -1).limit(500).to_list(500)
        return (
            "Governance & Audit Report",
            ["Audit ID", "Timestamp", "User", "Role", "Action", "Module", "Entity ID", "Reason"],
            [[d["id"], d["timestamp"][:19], d["user_name"], d["user_role"], d["action"], d["module"], d["entity_id"], d.get("reason") or "-"] for d in docs],
        )
    raise HTTPException(status_code=404, detail=f"Unknown report key '{report_key}'")


@router.get("/preview/{report_key}")
async def preview_report(report_key: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    if is_requester(current_user) or "reports" not in (current_user.get("allowed_modules") or []):
        raise HTTPException(status_code=403, detail="Report access is not permitted")
    title, headers, rows = await _build_report_dataset(report_key)
    return {"title": title, "headers": headers, "rows": rows}


@router.get("/export/{report_key}")
async def export_report(
    report_key: str,
    fmt: str = Query("excel", pattern="^(excel|pdf)$"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if is_requester(current_user) or "reports" not in (current_user.get("allowed_modules") or []):
        raise HTTPException(status_code=403, detail="Report export is not permitted")
    title, headers, rows = await _build_report_dataset(report_key)
    if fmt == "excel":
        data = generate_excel_report(title, headers, rows)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="EduProcure_{report_key}.xlsx"'},
        )
    data = generate_pdf_report(title, headers, rows)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="EduProcure_{report_key}.pdf"'},
    )
