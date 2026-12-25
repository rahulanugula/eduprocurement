import copy
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, get_config_value, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import enforce_segregation_of_duties, get_current_user, require_phase1_pr_enabled, require_roles
from app.routers.budgets import post_budget_txn

router = APIRouter(prefix="/api/purchase-orders", tags=["Purchase Orders"])


class POLineInput(BaseModel):
    pr_id: Optional[str] = ""
    requirement_id: Optional[str] = ""
    item_id: Optional[str] = ""
    item_name: str
    item_type: str = "Consumable"
    description: Optional[str] = ""
    quantity: float
    unit_of_measurement: str = "Nos"
    unit_price: float
    tax_pct: float = 18.0
    department_name: Optional[str] = ""


class POCreate(BaseModel):
    pr_ids: List[str]
    rfq_id: Optional[str] = None
    vendor_id: str
    po_date: str
    delivery_location: str
    expected_delivery_date: str
    payment_terms: str = "Net 30 days from GRN & Invoice Verification"
    warranty_terms: str = "12 Months Standard Warranty"
    terms_and_conditions: str = "Standard Prakriti School Purchase Order Terms apply."
    advance_payment_pct: float = 0.0
    is_service_po: bool = False
    is_direct_or_emergency: bool = False
    items: List[POLineInput]


class POApproval(BaseModel):
    approved: bool
    remarks: str


class POAcknowledge(BaseModel):
    vendor_reference: str
    confirmed_delivery_date: str
    remarks: Optional[str] = ""


class POAmendmentCreate(BaseModel):
    reason: str
    expected_delivery_date: Optional[str] = None
    delivery_location: Optional[str] = None
    payment_terms: Optional[str] = None
    items: List[POLineInput]


class POStatusAction(BaseModel):
    action: str  # Hold, Resume, Short Close, Cancel
    reason: str


@router.get("")
async def list_purchase_orders(
    status: Optional[str] = Query(None),
    vendor_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if status:
        filt["status"] = status
    if vendor_id:
        filt["vendor_id"] = vendor_id
    docs = await db["purchase_orders"].find(filt).sort("created_at", -1).to_list(300)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.get("/{po_id}")
async def get_purchase_order(
    po_id: str,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    doc = await db["purchase_orders"].find_one({"id": po_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Purchase Order not found")
    doc.pop("_id", None)
    return doc


@router.post("")
async def create_purchase_order(
    payload: POCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Management/Admin", "System Administrator"])
    ),
):
    require_phase1_pr_enabled()
    if not payload.items or not payload.pr_ids:
        raise HTTPException(status_code=400, detail="PO must reference at least one approved PR and line item")

    db = get_db()
    vendor = await db["vendors"].find_one({"id": payload.vendor_id})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    if vendor.get("approval_status") in ("Suspended", "Blocked", "Inactive"):
        raise HTTPException(status_code=400, detail=f"Vendor {vendor['company_name']} is {vendor['approval_status']} and cannot receive POs")

    prs = {}
    for pid in payload.pr_ids:
        pr = await db["purchase_requisitions"].find_one({"id": pid})
        if not pr:
            raise HTTPException(status_code=404, detail=f"PR {pid} not found")
        if pr["status"] not in ("Approved", "RFQ Created", "PO Partially Created"):
            raise HTTPException(status_code=400, detail=f"PR {pid} must be approved before PO creation (status: {pr['status']})")
        # Validate no backdated PO before PR approval
        if pr.get("approved_at") and payload.po_date < pr["approved_at"][:10]:
            raise HTTPException(status_code=400, detail=f"Backdated PO prevented: PO date ({payload.po_date}) precedes PR approval date ({pr['approved_at'][:10]}).")
        prs[pid] = pr

    # Enforce vendor selection approval unless direct/low-value/emergency
    if payload.rfq_id:
        rfq = await db["rfqs"].find_one({"id": payload.rfq_id})
        if not rfq or rfq.get("selection_status") != "Approved":
            raise HTTPException(status_code=400, detail="RFQ vendor selection must be approved before issuing a Purchase Order")
        if rfq.get("selected_vendor_id") != payload.vendor_id:
            raise HTTPException(status_code=400, detail="PO vendor must match the approved vendor from Comparative Statement selection")
    else:
        any_pr = next(iter(prs.values()))
        if not (payload.is_direct_or_emergency or any_pr.get("direct_purchase_eligible") or any_pr.get("is_emergency") or any_pr.get("is_single_source")):
            raise HTTPException(
                status_code=400,
                detail="Standard procurement requires an approved RFQ & Vendor Selection before PO creation.",
            )

    subtotal = 0.0
    tax_total = 0.0
    lines: List[Dict[str, Any]] = []
    dept_alloc: Dict[str, float] = {}
    for idx, ln in enumerate(payload.items):
        base = round(ln.quantity * ln.unit_price, 2)
        tax_amt = round(base * ln.tax_pct / 100.0, 2)
        total = round(base + tax_amt, 2)
        subtotal = round(subtotal + base, 2)
        tax_total = round(tax_total + tax_amt, 2)
        d_name = ln.department_name or (prs[ln.pr_id]["department_name"] if ln.pr_id in prs else next(iter(prs.values()))["department_name"])
        dept_alloc[d_name] = round(dept_alloc.get(d_name, 0.0) + total, 2)
        lines.append({
            "line_no": idx + 1,
            "pr_id": ln.pr_id or payload.pr_ids[0],
            "requirement_id": ln.requirement_id or "",
            "item_id": ln.item_id or "",
            "item_name": ln.item_name,
            "item_type": ln.item_type,
            "description": ln.description or "",
            "quantity": ln.quantity,
            "unit_of_measurement": ln.unit_of_measurement,
            "unit_price": ln.unit_price,
            "tax_pct": ln.tax_pct,
            "base_amount": base,
            "tax_amount": tax_amt,
            "line_total": total,
            "department_name": d_name,
            "received_qty": 0.0,
            "accepted_qty": 0.0,
            "invoiced_qty": 0.0,
        })

    grand_total = round(subtotal + tax_total, 2)
    po_id = await next_sequence_code("PO", include_year=True, pad=5)
    primary_pr = next(iter(prs.values()))
    doc = {
        "id": po_id,
        "po_number": po_id,
        "version": 1,
        "pr_ids": payload.pr_ids,
        "rfq_id": payload.rfq_id or "",
        "budget_id": primary_pr["budget_id"],
        "department_name": ", ".join(sorted(dept_alloc.keys())),
        "department_allocation": dept_alloc,
        "vendor_id": vendor["id"],
        "vendor_name": vendor["company_name"],
        "vendor_gst": vendor.get("gst_number", ""),
        "po_date": payload.po_date,
        "delivery_location": payload.delivery_location,
        "expected_delivery_date": payload.expected_delivery_date,
        "payment_terms": payload.payment_terms,
        "warranty_terms": payload.warranty_terms,
        "terms_and_conditions": payload.terms_and_conditions,
        "advance_payment_pct": payload.advance_payment_pct,
        "is_service_po": payload.is_service_po or all(l["item_type"] == "Service" for l in lines),
        "items": lines,
        "subtotal_amount": subtotal,
        "tax_amount": tax_total,
        "total_amount": grand_total,
        "received_value": 0.0,
        "invoiced_value": 0.0,
        "paid_value": 0.0,
        "status": "Pending Approval",
        "budget_committed": False,
        "amendments": [],
        "version_history": [],
        "created_by_id": current_user["id"],
        "created_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
        "timeline": [
            {
                "status": "Pending Approval",
                "actor": current_user["full_name"],
                "timestamp": utc_now_iso(),
                "note": f"Draft PO v1 generated for ₹{grand_total:,.2f} to {vendor['company_name']}",
            }
        ],
    }
    await db["purchase_orders"].insert_one(doc)
    for pid in payload.pr_ids:
        await db["purchase_requisitions"].update_one({"id": pid}, {"$addToSet": {"po_ids": po_id}})

    await log_audit(current_user, "PO_CREATED", "PurchaseOrders", "PurchaseOrder", po_id, new_value={"vendor": vendor["company_name"], "total": grand_total})
    await create_notification(
        title=f"PO Approval Required: {po_id}",
        message=f"PO for {vendor['company_name']} (₹{grand_total:,.2f}) awaits Principal/Finance approval.",
        category="Procurement",
        severity="info",
        target_roles=["Principal", "Finance Officer", "Management/Admin"],
        entity_type="PurchaseOrder",
        entity_id=po_id,
        action_url="/purchase-orders",
    )
    doc.pop("_id", None)
    return doc


@router.put("/{po_id}/approve")
async def approve_po(
    po_id: str,
    payload: POApproval,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Principal", "Finance Officer", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    po = await db["purchase_orders"].find_one({"id": po_id})
    if not po:
        raise HTTPException(status_code=404, detail="PO not found")
    if po["status"] != "Pending Approval":
        raise HTTPException(status_code=400, detail=f"PO in '{po['status']}' cannot be approved")

    await enforce_segregation_of_duties(current_user, po["created_by_id"], "approve", "PurchaseOrder", po_id)

    if not payload.approved:
        await db["purchase_orders"].update_one(
            {"id": po_id},
            {
                "$set": {"status": "Cancelled", "updated_at": utc_now_iso()},
                "$push": {"timeline": {"status": "Cancelled", "actor": current_user["full_name"], "timestamp": utc_now_iso(), "note": payload.remarks}},
            },
        )
        await log_audit(current_user, "PO_REJECTED", "PurchaseOrders", "PurchaseOrder", po_id, reason=payload.remarks)
        updated = await db["purchase_orders"].find_one({"id": po_id})
        updated.pop("_id", None)
        return updated

    # Convert PR reserved budget into PO committed expenditure
    pr_list = await db["purchase_requisitions"].find({"id": {"$in": po.get("pr_ids", [])}}).to_list(20)
    pr_est_sum = sum(float(p.get("total_estimated_value", 0)) for p in pr_list)
    release_res = min(pr_est_sum, float(po["total_amount"]))
    if po.get("budget_id"):
        if release_res > 0:
            await post_budget_txn(po["budget_id"], "RELEASE_RESERVE", release_res, "PurchaseOrder", po_id, current_user, f"Released PR reservation upon {po_id} approval")
        await post_budget_txn(po["budget_id"], "COMMIT", float(po["total_amount"]), "PurchaseOrder", po_id, current_user, f"Committed expenditure on {po_id}")

    # Preserve immutable V1 snapshot
    v1_snapshot = copy.deepcopy(po)
    v1_snapshot.pop("_id", None)
    v1_snapshot.pop("version_history", None)
    v1_snapshot["snapshot_status"] = "Approved V1"

    await db["purchase_orders"].update_one(
        {"id": po_id},
        {
            "$set": {
                "status": "Issued",
                "budget_committed": True,
                "approved_by": current_user["full_name"],
                "approved_at": utc_now_iso(),
                "issued_at": utc_now_iso(),
                "updated_at": utc_now_iso(),
            },
            "$push": {
                "version_history": v1_snapshot,
                "timeline": {"status": "Approved & Issued", "actor": current_user["full_name"], "timestamp": utc_now_iso(), "note": payload.remarks},
            },
        },
    )
    # Increment vendor total orders
    await db["vendors"].update_one({"id": po["vendor_id"]}, {"$inc": {"performance_metrics.total_orders": 1}})
    await log_audit(current_user, "PO_APPROVED_ISSUED", "PurchaseOrders", "PurchaseOrder", po_id, previous_value="Pending Approval", new_value="Issued", reason=payload.remarks)
    await create_notification(
        title=f"PO Issued — Awaiting Delivery: {po_id}",
        message=f"PO {po_id} ({po['vendor_name']}) for ₹{po['total_amount']:,.2f} is issued. Expected by {po['expected_delivery_date']}.",
        category="Receiving",
        severity="info",
        target_roles=["Store Manager", "Procurement Officer"],
        entity_type="PurchaseOrder",
        entity_id=po_id,
        action_url="/receiving",
    )
    updated = await db["purchase_orders"].find_one({"id": po_id})
    updated.pop("_id", None)
    return updated


@router.put("/{po_id}/acknowledge")
async def acknowledge_po(
    po_id: str,
    payload: POAcknowledge,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    po = await db["purchase_orders"].find_one({"id": po_id})
    if not po:
        raise HTTPException(status_code=404, detail="PO not found")
    if po["status"] != "Issued":
        raise HTTPException(status_code=400, detail="Only Issued POs can be vendor-acknowledged")
    await db["purchase_orders"].update_one(
        {"id": po_id},
        {
            "$set": {
                "status": "Vendor Acknowledged",
                "vendor_acknowledgement": {
                    "vendor_reference": payload.vendor_reference,
                    "confirmed_delivery_date": payload.confirmed_delivery_date,
                    "remarks": payload.remarks or "",
                    "recorded_by": current_user["full_name"],
                    "recorded_at": utc_now_iso(),
                },
                "expected_delivery_date": payload.confirmed_delivery_date,
                "updated_at": utc_now_iso(),
            },
            "$push": {
                "timeline": {
                    "status": "Vendor Acknowledged",
                    "actor": current_user["full_name"],
                    "timestamp": utc_now_iso(),
                    "note": f"Vendor ref: {payload.vendor_reference}, ETA: {payload.confirmed_delivery_date}",
                }
            },
        },
    )
    updated = await db["purchase_orders"].find_one({"id": po_id})
    updated.pop("_id", None)
    return updated


@router.post("/{po_id}/amend")
async def amend_po(
    po_id: str,
    payload: POAmendmentCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    """Create a controlled PO Amendment without overwriting original approved version history."""
    db = get_db()
    po = await db["purchase_orders"].find_one({"id": po_id})
    if not po:
        raise HTTPException(status_code=404, detail="PO not found")
    if po["status"] in ("Closed", "Short Closed", "Cancelled"):
        raise HTTPException(status_code=400, detail=f"Cannot amend a {po['status']} PO")

    old_total = float(po["total_amount"])
    subtotal = 0.0
    tax_total = 0.0
    new_lines = []
    existing_by_name = {ln["item_name"]: ln for ln in po.get("items", [])}
    for idx, ln in enumerate(payload.items):
        base = round(ln.quantity * ln.unit_price, 2)
        tax_amt = round(base * ln.tax_pct / 100.0, 2)
        subtotal = round(subtotal + base, 2)
        tax_total = round(tax_total + tax_amt, 2)
        prev_ln = existing_by_name.get(ln.item_name, {})
        if ln.quantity < float(prev_ln.get("received_qty", 0)):
            raise HTTPException(status_code=400, detail=f"Amended qty for {ln.item_name} cannot be less than already received qty ({prev_ln.get('received_qty')})")
        new_lines.append({
            "line_no": idx + 1,
            "pr_id": ln.pr_id or po["pr_ids"][0],
            "requirement_id": ln.requirement_id or prev_ln.get("requirement_id", ""),
            "item_id": ln.item_id or prev_ln.get("item_id", ""),
            "item_name": ln.item_name,
            "item_type": ln.item_type,
            "description": ln.description or "",
            "quantity": ln.quantity,
            "unit_of_measurement": ln.unit_of_measurement,
            "unit_price": ln.unit_price,
            "tax_pct": ln.tax_pct,
            "base_amount": base,
            "tax_amount": tax_amt,
            "line_total": round(base + tax_amt, 2),
            "department_name": ln.department_name or prev_ln.get("department_name", ""),
            "received_qty": float(prev_ln.get("received_qty", 0)),
            "accepted_qty": float(prev_ln.get("accepted_qty", 0)),
            "invoiced_qty": float(prev_ln.get("invoiced_qty", 0)),
        })

    new_total = round(subtotal + tax_total, 2)
    delta = round(new_total - old_total, 2)
    new_ver = int(po.get("version", 1)) + 1

    # Save snapshot before applying amendment
    snap = copy.deepcopy(po)
    snap.pop("_id", None)
    snap.pop("version_history", None)

    amd_id = f"{po_id}-AMD{new_ver}"
    amendment_record = {
        "amendment_id": amd_id,
        "version": new_ver,
        "previous_total": old_total,
        "new_total": new_total,
        "value_delta": delta,
        "reason": payload.reason,
        "amended_by": current_user["full_name"],
        "amended_at": utc_now_iso(),
    }

    if po.get("budget_committed") and po.get("budget_id") and delta != 0:
        if delta > 0:
            await post_budget_txn(po["budget_id"], "COMMIT", delta, "POAmendment", amd_id, current_user, f"Amendment +{delta}: {payload.reason}")
        else:
            await post_budget_txn(po["budget_id"], "RELEASE_COMMIT", abs(delta), "POAmendment", amd_id, current_user, f"Amendment {delta}: {payload.reason}")

    await db["purchase_orders"].update_one(
        {"id": po_id},
        {
            "$set": {
                "version": new_ver,
                "items": new_lines,
                "subtotal_amount": subtotal,
                "tax_amount": tax_total,
                "total_amount": new_total,
                "expected_delivery_date": payload.expected_delivery_date or po["expected_delivery_date"],
                "delivery_location": payload.delivery_location or po["delivery_location"],
                "payment_terms": payload.payment_terms or po["payment_terms"],
                "updated_at": utc_now_iso(),
            },
            "$push": {
                "version_history": snap,
                "amendments": amendment_record,
                "timeline": {"status": f"Amended (V{new_ver})", "actor": current_user["full_name"], "timestamp": utc_now_iso(), "note": f"Delta ₹{delta:,.2f} — {payload.reason}"},
            },
        },
    )
    await log_audit(current_user, "PO_AMENDED", "PurchaseOrders", "PurchaseOrder", po_id, previous_value={"version": po.get("version"), "total": old_total}, new_value={"version": new_ver, "total": new_total}, reason=payload.reason)
    updated = await db["purchase_orders"].find_one({"id": po_id})
    updated.pop("_id", None)
    return updated


@router.put("/{po_id}/status-action")
async def po_status_action(
    po_id: str,
    payload: POStatusAction,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Principal", "Finance Officer", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    po = await db["purchase_orders"].find_one({"id": po_id})
    if not po:
        raise HTTPException(status_code=404, detail="PO not found")

    act = payload.action
    new_status = po["status"]
    if act == "Hold":
        new_status = "On Hold"
    elif act == "Resume":
        new_status = "Issued"
    elif act == "Short Close":
        new_status = "Short Closed"
        unreceived_val = max(0.0, round(float(po["total_amount"]) - float(po.get("received_value", 0)), 2))
        if po.get("budget_committed") and po.get("budget_id") and unreceived_val > 0:
            await post_budget_txn(po["budget_id"], "RELEASE_COMMIT", unreceived_val, "POShortClose", po_id, current_user, payload.reason)
    elif act == "Cancel":
        if float(po.get("received_value", 0)) > 0:
            raise HTTPException(status_code=400, detail="Cannot cancel PO with received goods — use Short Close instead")
        new_status = "Cancelled"
        if po.get("budget_committed") and po.get("budget_id"):
            await post_budget_txn(po["budget_id"], "RELEASE_COMMIT", float(po["total_amount"]), "POCancel", po_id, current_user, payload.reason)
    else:
        raise HTTPException(status_code=400, detail="Action must be Hold, Resume, Short Close, or Cancel")

    await db["purchase_orders"].update_one(
        {"id": po_id},
        {
            "$set": {"status": new_status, "updated_at": utc_now_iso()},
            "$push": {"timeline": {"status": new_status, "actor": current_user["full_name"], "timestamp": utc_now_iso(), "note": payload.reason}},
        },
    )
    await log_audit(current_user, f"PO_{act.upper().replace(' ', '_')}", "PurchaseOrders", "PurchaseOrder", po_id, previous_value=po["status"], new_value=new_status, reason=payload.reason)
    updated = await db["purchase_orders"].find_one({"id": po_id})
    updated.pop("_id", None)
    return updated
