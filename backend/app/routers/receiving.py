import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import get_current_user, require_phase1_pr_enabled, require_roles
from app.routers.inventory import post_stock_ledger

router = APIRouter(prefix="/api/receiving", tags=["Goods Receipt (GRN) & Inspection"])


class GRNLineInput(BaseModel):
    item_id: Optional[str] = ""
    item_name: str
    item_type: str = "Consumable"
    ordered_qty: float
    received_qty: float
    unit_price: float = 0.0
    tax_pct: float = 18.0
    unit_of_measurement: str = "Nos"
    batch_or_serial: Optional[str] = ""
    remarks: Optional[str] = ""


class GRNCreate(BaseModel):
    po_id: str
    received_date: str
    store_id: str = "STR-CENTRAL"
    challan_or_eway_bill: Optional[str] = ""
    direct_to_department: bool = False
    delivery_department_name: Optional[str] = ""
    is_service_completion: bool = False
    remarks: Optional[str] = ""
    attachments: Optional[List[Dict[str, Any]]] = None
    items: List[GRNLineInput]


class InspectionLineInput(BaseModel):
    item_name: str
    accepted_qty: float
    rejected_qty: float = 0.0
    damaged_qty: float = 0.0
    serial_numbers: Optional[List[str]] = None
    inspection_remarks: str = ""


class GRNInspectionInput(BaseModel):
    lines: List[InspectionLineInput]
    overall_remarks: str


class RTVCreate(BaseModel):
    item_name: str
    quantity: float
    reason: str
    resolution_type: str = "Replacement Expected"  # Replacement Expected, Credit Note Expected


class GRNReversalInput(BaseModel):
    reason: str


@router.get("/grns")
async def list_grns(
    po_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Store Manager", "Procurement Officer", "Finance Officer", "Asset Manager", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if po_id:
        filt["po_id"] = po_id
    if status:
        filt["status"] = status
    docs = await db["goods_receipts"].find(filt).sort("created_at", -1).to_list(300)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/grns")
async def create_grn(
    payload: GRNCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Store Manager", "Procurement Officer", "Department Head (HOD)", "Asset Manager", "System Administrator", "Management/Admin"])
    ),
):
    require_phase1_pr_enabled()
    if not payload.items:
        raise HTTPException(status_code=400, detail="GRN must have at least one received line")
    db = get_db()
    po = await db["purchase_orders"].find_one({"id": payload.po_id})
    if not po:
        raise HTTPException(status_code=404, detail="PO not found")
    if po["status"] in ("Draft", "Pending Approval", "Cancelled", "On Hold", "Closed"):
        raise HTTPException(status_code=400, detail=f"Cannot record GRN against PO in status '{po['status']}'")

    is_service = payload.is_service_completion or po.get("is_service_po", False)
    prefix = "SRV" if is_service else "GRN"
    grn_id = await next_sequence_code(prefix, include_year=True, pad=5)

    po_lines_map = {ln["item_name"]: ln for ln in po.get("items", [])}
    grn_lines: List[Dict[str, Any]] = []
    for ln in payload.items:
        po_ln = po_lines_map.get(ln.item_name, {})
        prev_rec = float(po_ln.get("received_qty", 0))
        ordered = float(po_ln.get("quantity", ln.ordered_qty))
        shortage_excess = round((prev_rec + ln.received_qty) - ordered, 2)
        grn_lines.append({
            "item_id": ln.item_id or po_ln.get("item_id", ""),
            "item_name": ln.item_name,
            "item_type": ln.item_type or po_ln.get("item_type", "Consumable"),
            "unit_of_measurement": ln.unit_of_measurement or po_ln.get("unit_of_measurement", "Nos"),
            "ordered_qty": ordered,
            "previously_received_qty": prev_rec,
            "received_qty": ln.received_qty,
            "accepted_qty": 0.0,
            "rejected_qty": 0.0,
            "damaged_qty": 0.0,
            "shortage_excess_qty": shortage_excess,
            "unit_price": float(po_ln.get("unit_price", ln.unit_price)),
            "tax_pct": float(po_ln.get("tax_pct", ln.tax_pct)),
            "batch_or_serial": ln.batch_or_serial or "",
            "serial_numbers": [],
            "remarks": ln.remarks or "",
        })

    doc = {
        "id": grn_id,
        "grn_number": grn_id,
        "receipt_type": "Service Completion Confirmation" if is_service else "Goods Receipt Note",
        "po_id": payload.po_id,
        "vendor_id": po["vendor_id"],
        "vendor_name": po["vendor_name"],
        "received_date": payload.received_date,
        "store_id": payload.store_id,
        "challan_or_eway_bill": payload.challan_or_eway_bill or "",
        "direct_to_department": payload.direct_to_department,
        "delivery_department_name": payload.delivery_department_name or po.get("department_name", ""),
        "remarks": payload.remarks or "",
        "attachments": payload.attachments or [],
        "items": grn_lines,
        "status": "Pending Inspection",  # Physical receipt != Technical acceptance!
        "inspection": None,
        "rtv_records": [],
        "received_by_id": current_user["id"],
        "received_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
    }
    await db["goods_receipts"].insert_one(doc)
    await log_audit(current_user, "GRN_RECORDED", "Receiving", "GoodsReceipt", grn_id, new_value={"po_id": payload.po_id, "lines": len(grn_lines)})
    await create_notification(
        title=f"Inspection Required: {grn_id}",
        message=f"Delivery received against {payload.po_id} ({po['vendor_name']}). Perform technical inspection before inventory posting.",
        category="Receiving",
        severity="info",
        target_roles=["Technical Evaluator", "Store Manager", "Department Head (HOD)", "Asset Manager"],
        entity_type="GoodsReceipt",
        entity_id=grn_id,
        action_url="/receiving",
    )
    doc.pop("_id", None)
    return doc


@router.put("/grns/{grn_id}/inspect")
async def inspect_and_accept_grn(
    grn_id: str,
    payload: GRNInspectionInput,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Technical Evaluator", "Store Manager", "Department Head (HOD)", "Asset Manager", "System Administrator", "Management/Admin"])
    ),
):
    """
    Physical Receipt != Technical Acceptance:
    - ONLY accepted_qty is posted to usable Inventory (or Asset staging).
    - Rejected/damaged qty is tracked separately in Quarantine / RTV.
    """
    db = get_db()
    grn = await db["goods_receipts"].find_one({"id": grn_id})
    if not grn:
        raise HTTPException(status_code=404, detail="GRN not found")
    if grn["status"] != "Pending Inspection":
        raise HTTPException(status_code=400, detail=f"GRN is '{grn['status']}', already inspected or reversed")

    po = await db["purchase_orders"].find_one({"id": grn["po_id"]})
    insp_map = {ln.item_name: ln for ln in payload.lines}

    updated_items = []
    total_accepted_val = 0.0
    total_received_all = 0.0
    total_accepted_all = 0.0
    has_rejection = False

    for gl in grn["items"]:
        il = insp_map.get(gl["item_name"])
        if not il:
            raise HTTPException(status_code=400, detail=f"Inspection result missing for '{gl['item_name']}'")
        if round(il.accepted_qty + il.rejected_qty + il.damaged_qty, 2) > float(gl["received_qty"]) + 0.001:
            raise HTTPException(status_code=400, detail=f"Accepted+Rejected+Damaged exceeds received quantity for {gl['item_name']}")

        gl["accepted_qty"] = il.accepted_qty
        gl["rejected_qty"] = il.rejected_qty
        gl["damaged_qty"] = il.damaged_qty
        gl["serial_numbers"] = il.serial_numbers or []
        gl["inspection_remarks"] = il.inspection_remarks
        updated_items.append(gl)

        total_received_all += float(gl["received_qty"])
        total_accepted_all += float(il.accepted_qty)
        if il.rejected_qty > 0 or il.damaged_qty > 0:
            has_rejection = True

        line_acc_val = round(il.accepted_qty * float(gl["unit_price"]) * (1 + float(gl.get("tax_pct", 0)) / 100.0), 2)
        total_accepted_val = round(total_accepted_val + line_acc_val, 2)

        # Post ONLY accepted stock to inventory (skip for Services)
        if gl.get("item_id") and gl.get("item_type") != "Service" and grn.get("receipt_type") != "Service Completion Confirmation":
            if il.accepted_qty > 0:
                await post_stock_ledger(
                    item_id=gl["item_id"],
                    store_id=grn["store_id"],
                    txn_type="GRN_ACCEPT",
                    qty_delta=il.accepted_qty,
                    actor=current_user,
                    reference_type="GRN",
                    reference_id=grn_id,
                    unit_cost=float(gl["unit_price"]),
                    remarks=f"GRN Accepted ({grn_id} / PO {grn['po_id']})",
                )
            bad_qty = round(il.rejected_qty + il.damaged_qty, 2)
            if bad_qty > 0:
                await post_stock_ledger(
                    item_id=gl["item_id"],
                    store_id=grn["store_id"],
                    txn_type="QUARANTINE_IN",
                    qty_delta=bad_qty,
                    actor=current_user,
                    reference_type="GRN",
                    reference_id=grn_id,
                    remarks=f"Quarantined rejected/damaged goods on {grn_id}: {il.inspection_remarks}",
                )

    new_grn_status = "Partially Accepted" if has_rejection and total_accepted_all > 0 else ("Rejected" if total_accepted_all == 0 else "Accepted")
    inspection_doc = {
        "inspected_by_id": current_user["id"],
        "inspected_by_name": current_user["full_name"],
        "inspected_at": utc_now_iso(),
        "overall_remarks": payload.overall_remarks,
        "result": new_grn_status,
    }
    await db["goods_receipts"].update_one(
        {"id": grn_id},
        {"$set": {"items": updated_items, "status": new_grn_status, "inspection": inspection_doc}},
    )

    # Update PO received/accepted quantities and status
    if po:
        po_items = list(po.get("items", []))
        upd_map = {gl["item_name"]: gl for gl in updated_items}
        all_delivered = True
        for pl in po_items:
            gl = upd_map.get(pl["item_name"])
            if gl:
                pl["received_qty"] = round(float(pl.get("received_qty", 0)) + float(gl["accepted_qty"]), 2)
                pl["accepted_qty"] = round(float(pl.get("accepted_qty", 0)) + float(gl["accepted_qty"]), 2)
            if float(pl.get("accepted_qty", 0)) < float(pl.get("quantity", 0)):
                all_delivered = False

        new_po_status = "Fully Delivered" if all_delivered else "Partially Delivered"
        new_rec_val = round(float(po.get("received_value", 0)) + total_accepted_val, 2)
        await db["purchase_orders"].update_one(
            {"id": po["id"]},
            {
                "$set": {
                    "items": po_items,
                    "received_value": new_rec_val,
                    "status": new_po_status,
                    "updated_at": utc_now_iso(),
                },
                "$push": {
                    "timeline": {
                        "status": new_po_status,
                        "actor": current_user["full_name"],
                        "timestamp": utc_now_iso(),
                        "note": f"{grn_id} inspected ({new_grn_status}), accepted value ₹{total_accepted_val:,.2f}",
                    }
                },
            },
        )
        # Update Vendor Quality & OTD metrics
        vendor = await db["vendors"].find_one({"id": po["vendor_id"]})
        if vendor:
            perf = dict(vendor.get("performance_metrics") or {})
            batch_q = round((total_accepted_all / total_received_all) * 100, 1) if total_received_all > 0 else 100.0
            prev_q = float(perf.get("quality_acceptance_pct", 100.0))
            perf["quality_acceptance_pct"] = round((prev_q + batch_q) / 2, 1)
            on_time = grn["received_date"] <= po.get("expected_delivery_date", "9999-12-31")
            prev_otd = float(perf.get("on_time_delivery_pct", 100.0))
            perf["on_time_delivery_pct"] = round((prev_otd + (100.0 if on_time else 60.0)) / 2, 1)
            await db["vendors"].update_one({"id": po["vendor_id"]}, {"$set": {"performance_metrics": perf}})

    await log_audit(current_user, "GRN_INSPECTED", "Receiving", "GoodsReceipt", grn_id, new_value={"status": new_grn_status, "accepted_value": total_accepted_val}, reason=payload.overall_remarks)
    await create_notification(
        title=f"GRN {new_grn_status}: {grn_id}",
        message=f"Goods inspected for PO {grn['po_id']}. Ready for Invoice 3-Way Matching.",
        category="Finance",
        severity="warning" if has_rejection else "info",
        target_roles=["Finance Officer", "Procurement Officer"],
        entity_type="GoodsReceipt",
        entity_id=grn_id,
        action_url="/invoices",
    )
    updated = await db["goods_receipts"].find_one({"id": grn_id})
    updated.pop("_id", None)
    return updated


@router.post("/grns/{grn_id}/rtv")
async def create_rtv(
    grn_id: str,
    payload: RTVCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Store Manager", "Procurement Officer", "System Administrator", "Management/Admin"])
    ),
):
    """Create Rejection Note & Return-to-Vendor (RTV) for rejected/damaged items."""
    db = get_db()
    grn = await db["goods_receipts"].find_one({"id": grn_id})
    if not grn:
        raise HTTPException(status_code=404, detail="GRN not found")
    rtv_id = await next_sequence_code("RTV", include_year=True, pad=4)
    rtv = {
        "rtv_id": rtv_id,
        "item_name": payload.item_name,
        "quantity": payload.quantity,
        "reason": payload.reason,
        "resolution_type": payload.resolution_type,
        "status": "Returned to Vendor",
        "created_by": current_user["full_name"],
        "created_at": utc_now_iso(),
    }
    for gl in grn["items"]:
        if gl["item_name"] == payload.item_name and gl.get("item_id"):
            await post_stock_ledger(
                item_id=gl["item_id"],
                store_id=grn["store_id"],
                txn_type="QUARANTINE_OUT",
                qty_delta=payload.quantity,
                actor=current_user,
                reference_type="RTV",
                reference_id=rtv_id,
                remarks=f"Returned to vendor via {rtv_id}: {payload.reason}",
            )
    await db["goods_receipts"].update_one({"id": grn_id}, {"$push": {"rtv_records": rtv}})
    await log_audit(current_user, "RTV_CREATED", "Receiving", "GoodsReceipt", grn_id, new_value=rtv, reason=payload.reason)
    return rtv


@router.post("/grns/{grn_id}/reverse")
async def reverse_grn(
    grn_id: str,
    payload: GRNReversalInput,
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Management/Admin", "Principal", "System Administrator"])),
):
    db = get_db()
    grn = await db["goods_receipts"].find_one({"id": grn_id})
    if not grn:
        raise HTTPException(status_code=404, detail="GRN not found")
    if grn["status"] == "Reversed":
        raise HTTPException(status_code=400, detail="GRN already reversed")

    # Prevent reversal if already invoiced
    linked_inv = await db["invoices"].find_one({"grn_ids": grn_id, "status": {"$ne": "Cancelled"}})
    if linked_inv:
        raise HTTPException(status_code=400, detail=f"Cannot reverse GRN linked to Invoice {linked_inv['id']}. Cancel/Credit Note invoice first.")

    for gl in grn["items"]:
        if gl.get("item_id") and float(gl.get("accepted_qty", 0)) > 0:
            await post_stock_ledger(
                item_id=gl["item_id"],
                store_id=grn["store_id"],
                txn_type="ADJUSTMENT",
                qty_delta=-float(gl["accepted_qty"]),
                actor=current_user,
                reference_type="GRNReversal",
                reference_id=grn_id,
                remarks=f"GRN Reversed: {payload.reason}",
            )
    await db["goods_receipts"].update_one(
        {"id": grn_id},
        {"$set": {"status": "Reversed", "reversed_by": current_user["full_name"], "reversed_at": utc_now_iso(), "reversal_reason": payload.reason}},
    )
    await log_audit(current_user, "GRN_REVERSED", "Receiving", "GoodsReceipt", grn_id, previous_value=grn["status"], new_value="Reversed", reason=payload.reason)
    return {"message": f"GRN {grn_id} reversed"}
