from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, get_config_value, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import enforce_segregation_of_duties, get_current_user, require_phase1_pr_enabled, require_roles
from app.routers.budgets import post_budget_txn

router = APIRouter(prefix="/api/invoices", tags=["Invoices, 3-Way Matching & Payments"])


class InvoiceLineInput(BaseModel):
    item_name: str
    quantity: float
    unit_price: float
    tax_pct: float = 18.0


class InvoiceCreate(BaseModel):
    vendor_invoice_number: str
    vendor_id: str
    po_id: str
    grn_ids: List[str] = []
    invoice_date: str
    invoice_received_date: str
    due_date: str
    taxable_amount: float
    tax_amount: float
    gross_amount: float
    advance_adjustment: float = 0.0
    credit_note_adjustment: float = 0.0
    tds_deduction: float = 0.0
    notes: Optional[str] = ""
    attachments: Optional[List[Dict[str, Any]]] = None
    items: List[InvoiceLineInput]


class ExceptionResolutionInput(BaseModel):
    resolution_action: str  # Accept With Tolerance, Credit Note Adjusted, Reject Invoice
    remarks: str
    adjusted_payable_amount: Optional[float] = None


class PaymentProposalCreate(BaseModel):
    amount: float
    payment_mode: str = "NEFT/RTGS"  # NEFT/RTGS, IMPS, Cheque, UPI
    remarks: Optional[str] = ""


class PaymentApprovalInput(BaseModel):
    approved: bool
    remarks: str


class PaymentSettlementInput(BaseModel):
    bank_reference_number: str
    settlement_date: str
    remarks: Optional[str] = ""


async def _run_three_way_match(db: Any, inv: Dict[str, Any], po: Dict[str, Any], grns: List[Dict[str, Any]]) -> Dict[str, Any]:
    tol_cfg = await get_config_value("invoice_matching_tolerances", {
        "price_tolerance_pct": 2.0,
        "qty_tolerance_pct": 0.0,
        "amount_tolerance_abs": 50.0,
    })
    price_tol = float(tol_cfg.get("price_tolerance_pct", 2.0))
    qty_tol = float(tol_cfg.get("qty_tolerance_pct", 0.0))
    amt_tol = float(tol_cfg.get("amount_tolerance_abs", 50.0))

    mismatches: List[Dict[str, Any]] = []
    if not grns:
        mismatches.append({
            "type": "MISSING_GRN",
            "severity": "High",
            "detail": f"No approved GRN / Service Acceptance attached for PO {po['id']}.",
        })

    # Validate GRN acceptance
    accepted_qty_by_item: Dict[str, float] = {}
    for g in grns:
        if g["status"] in ("Pending Inspection", "Rejected", "Reversed"):
            mismatches.append({
                "type": "UNACCEPTED_GRN",
                "severity": "High",
                "detail": f"GRN {g['id']} is in '{g['status']}' status — goods not technically accepted.",
            })
        for gl in g.get("items", []):
            accepted_qty_by_item[gl["item_name"]] = accepted_qty_by_item.get(gl["item_name"], 0.0) + float(gl.get("accepted_qty", 0))

    po_line_map = {pl["item_name"]: pl for pl in po.get("items", [])}
    for il in inv.get("items", []):
        name = il["item_name"]
        po_ln = po_line_map.get(name)
        if not po_ln:
            mismatches.append({"type": "UNAUTHORIZED_ITEM", "severity": "High", "detail": f"Item '{name}' not found on PO {po['id']}."})
            continue
        po_price = float(po_ln["unit_price"])
        if po_price > 0:
            pct_diff = ((float(il["unit_price"]) - po_price) / po_price) * 100.0
            if pct_diff > price_tol:
                mismatches.append({
                    "type": "PRICE_MISMATCH",
                    "severity": "High",
                    "detail": f"'{name}' billed at ₹{il['unit_price']:,.2f} vs PO price ₹{po_price:,.2f} (+{pct_diff:.1f}%, tolerance {price_tol}%).",
                })
        acc_qty = accepted_qty_by_item.get(name, 0.0)
        allowed_qty = acc_qty * (1.0 + qty_tol / 100.0)
        if float(il["quantity"]) > allowed_qty + 0.001:
            mismatches.append({
                "type": "QUANTITY_MISMATCH",
                "severity": "High",
                "detail": f"'{name}' invoiced qty {il['quantity']} exceeds accepted GRN qty {acc_qty}.",
            })

    # Tax / Gross arithmetic check
    expected_gross = round(float(inv["taxable_amount"]) + float(inv["tax_amount"]), 2)
    if abs(expected_gross - float(inv["gross_amount"])) > amt_tol:
        mismatches.append({
            "type": "TAX_OR_TOTAL_MISMATCH",
            "severity": "Medium",
            "detail": f"Taxable + Tax (₹{expected_gross:,.2f}) differs from Gross Amount (₹{inv['gross_amount']:,.2f}).",
        })

    # PO remaining ceiling check
    other_invs = await db["invoices"].find({"po_id": po["id"], "id": {"$ne": inv["id"]}, "status": {"$nin": ["Cancelled", "Rejected"]}}).to_list(50)
    prev_billed = sum(float(o.get("gross_amount", 0)) for o in other_invs)
    if prev_billed + float(inv["gross_amount"]) > float(po["total_amount"]) + amt_tol:
        mismatches.append({
            "type": "PO_VALUE_EXCEEDED",
            "severity": "High",
            "detail": f"Cumulative invoiced ₹{prev_billed + float(inv['gross_amount']):,.2f} exceeds PO total ₹{po['total_amount']:,.2f}.",
        })

    return {
        "matched": len(mismatches) == 0,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "checked_at": utc_now_iso(),
        "tolerances_applied": tol_cfg,
    }


@router.get("")
async def list_invoices(
    status: Optional[str] = Query(None),
    po_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Procurement Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if status:
        filt["status"] = status
    if po_id:
        filt["po_id"] = po_id
    docs = await db["invoices"].find(filt).sort("created_at", -1).to_list(300)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.get("/payments")
async def list_payments(
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    docs = await db["payments"].find({}).sort("created_at", -1).to_list(300)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("")
async def register_invoice(
    payload: InvoiceCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Procurement Officer", "Management/Admin", "System Administrator"])
    ),
):
    require_phase1_pr_enabled()
    db = get_db()
    vendor = await db["vendors"].find_one({"id": payload.vendor_id})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    po = await db["purchase_orders"].find_one({"id": payload.po_id})
    if not po:
        raise HTTPException(status_code=404, detail="PO not found")
    if po["vendor_id"] != payload.vendor_id:
        raise HTTPException(status_code=400, detail="Invoice vendor does not match PO vendor")

    # Duplicate invoice prevention
    norm_inv = payload.vendor_invoice_number.strip().upper()
    existing_all = await db["invoices"].find({"vendor_id": payload.vendor_id, "status": {"$nin": ["Cancelled", "Rejected"]}}).to_list(200)
    for ex in existing_all:
        if ex["vendor_invoice_number"].strip().upper() == norm_inv:
            raise HTTPException(
                status_code=409,
                detail=f"Duplicate invoice blocked: Vendor {vendor['company_name']} already submitted invoice '{payload.vendor_invoice_number}' ({ex['id']}).",
            )

    grns = []
    for gid in payload.grn_ids:
        g = await db["goods_receipts"].find_one({"id": gid, "po_id": payload.po_id})
        if g:
            grns.append(g)

    payable = round(
        payload.gross_amount - payload.advance_adjustment - payload.credit_note_adjustment - payload.tds_deduction,
        2,
    )
    if payable < 0:
        raise HTTPException(status_code=400, detail="Payable amount cannot be negative")

    inv_id = await next_sequence_code("INV", include_year=True, pad=5)
    doc = {
        "id": inv_id,
        "invoice_id": inv_id,
        "vendor_invoice_number": payload.vendor_invoice_number.strip(),
        "vendor_id": vendor["id"],
        "vendor_name": vendor["company_name"],
        "po_id": po["id"],
        "grn_ids": payload.grn_ids,
        "budget_id": po.get("budget_id", ""),
        "invoice_date": payload.invoice_date,
        "invoice_received_date": payload.invoice_received_date,
        "due_date": payload.due_date,
        "items": [i.model_dump() for i in payload.items],
        "taxable_amount": round(payload.taxable_amount, 2),
        "tax_amount": round(payload.tax_amount, 2),
        "gross_amount": round(payload.gross_amount, 2),
        "advance_adjustment": round(payload.advance_adjustment, 2),
        "credit_note_adjustment": round(payload.credit_note_adjustment, 2),
        "tds_deduction": round(payload.tds_deduction, 2),
        "payable_amount": payable,
        "paid_amount": 0.0,
        "notes": payload.notes or "",
        "attachments": payload.attachments or [],
        "registered_by_id": current_user["id"],
        "registered_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    match_result = await _run_three_way_match(db, doc, po, grns)
    doc["three_way_match"] = match_result
    doc["status"] = "Matched — Ready for Payment" if match_result["matched"] else "On Hold — Match Exception"

    await db["invoices"].insert_one(doc)
    await log_audit(
        current_user, "INVOICE_REGISTERED", "Invoices", "Invoice", inv_id,
        new_value={"vendor_inv": payload.vendor_invoice_number, "payable": payable, "matched": match_result["matched"]},
    )
    if not match_result["matched"]:
        await create_notification(
            title=f"3-Way Match Exception (Hold): {inv_id}",
            message=f"Invoice {payload.vendor_invoice_number} placed on hold ({match_result['mismatch_count']} mismatch(es)).",
            category="Finance",
            severity="urgent",
            target_roles=["Finance Officer", "Procurement Officer", "Management/Admin"],
            entity_type="Invoice",
            entity_id=inv_id,
            action_url="/invoices",
        )
    doc.pop("_id", None)
    return doc


@router.put("/{inv_id}/resolve-exception")
async def resolve_invoice_exception(
    inv_id: str,
    payload: ExceptionResolutionInput,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    inv = await db["invoices"].find_one({"id": inv_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    await enforce_segregation_of_duties(current_user, inv["registered_by_id"], "resolve match exception", "Invoice", inv_id)

    if payload.resolution_action == "Reject Invoice":
        new_status = "Rejected"
    else:
        new_status = "Matched — Ready for Payment"

    updates: Dict[str, Any] = {
        "status": new_status,
        "exception_resolution": {
            "action": payload.resolution_action,
            "remarks": payload.remarks,
            "resolved_by": current_user["full_name"],
            "resolved_at": utc_now_iso(),
        },
        "updated_at": utc_now_iso(),
    }
    if payload.adjusted_payable_amount is not None:
        updates["payable_amount"] = round(payload.adjusted_payable_amount, 2)

    await db["invoices"].update_one({"id": inv_id}, {"$set": updates})
    await log_audit(current_user, "INVOICE_EXCEPTION_RESOLVED", "Invoices", "Invoice", inv_id, previous_value=inv["status"], new_value=new_status, reason=payload.remarks)
    updated = await db["invoices"].find_one({"id": inv_id})
    updated.pop("_id", None)
    return updated


@router.post("/{inv_id}/propose-payment")
async def propose_payment(
    inv_id: str,
    payload: PaymentProposalCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Procurement Officer", "Management/Admin", "System Administrator"])
    ),
):
    require_phase1_pr_enabled()
    db = get_db()
    inv = await db["invoices"].find_one({"id": inv_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if inv["status"] not in ("Matched — Ready for Payment", "Partially Paid"):
        raise HTTPException(status_code=400, detail=f"Cannot propose payment when invoice is '{inv['status']}' (3-Way Match required)")

    remaining = round(float(inv["payable_amount"]) - float(inv.get("paid_amount", 0)), 2)
    if payload.amount <= 0 or payload.amount > remaining + 0.01:
        raise HTTPException(status_code=400, detail=f"Payment amount must be > 0 and <= remaining payable ₹{remaining:,.2f}")

    pay_id = await next_sequence_code("PAY", include_year=True, pad=5)
    pay_doc = {
        "id": pay_id,
        "payment_number": pay_id,
        "invoice_id": inv_id,
        "vendor_invoice_number": inv["vendor_invoice_number"],
        "po_id": inv["po_id"],
        "vendor_id": inv["vendor_id"],
        "vendor_name": inv["vendor_name"],
        "budget_id": inv.get("budget_id", ""),
        "amount": round(payload.amount, 2),
        "payment_mode": payload.payment_mode,
        "remarks": payload.remarks or "",
        "status": "Pending Approval",
        "proposed_by_id": current_user["id"],
        "proposed_by_name": current_user["full_name"],
        "proposed_at": utc_now_iso(),
        "approved_by": None,
        "approved_at": None,
        "bank_reference_number": "",
        "settlement_date": None,
        "created_at": utc_now_iso(),
    }
    await db["payments"].insert_one(pay_doc)
    await db["invoices"].update_one({"id": inv_id}, {"$set": {"status": "Payment Approval Pending", "updated_at": utc_now_iso()}})
    await log_audit(current_user, "PAYMENT_PROPOSED", "Payments", "Payment", pay_id, new_value={"invoice": inv_id, "amount": payload.amount})
    await create_notification(
        title=f"Payment Approval Required: {pay_id}",
        message=f"₹{payload.amount:,.2f} to {inv['vendor_name']} (Invoice {inv_id}) awaits Finance/Principal authorization.",
        category="Finance",
        severity="info",
        target_roles=["Finance Officer", "Principal", "Management/Admin"],
        entity_type="Payment",
        entity_id=pay_id,
        action_url="/invoices",
    )
    pay_doc.pop("_id", None)
    return pay_doc


@router.put("/payments/{pay_id}/approve")
async def approve_payment(
    pay_id: str,
    payload: PaymentApprovalInput,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    pay = await db["payments"].find_one({"id": pay_id})
    if not pay:
        raise HTTPException(status_code=404, detail="Payment proposal not found")
    if pay["status"] != "Pending Approval":
        raise HTTPException(status_code=400, detail=f"Payment is '{pay['status']}'")
    await enforce_segregation_of_duties(current_user, pay["proposed_by_id"], "approve payment", "Payment", pay_id)

    new_status = "Approved — Ready for Settlement" if payload.approved else "Rejected"
    await db["payments"].update_one(
        {"id": pay_id},
        {
            "$set": {
                "status": new_status,
                "approved_by": current_user["full_name"],
                "approved_by_id": current_user["id"],
                "approved_at": utc_now_iso(),
                "approval_remarks": payload.remarks,
            }
        },
    )
    if not payload.approved:
        await db["invoices"].update_one({"id": pay["invoice_id"]}, {"$set": {"status": "Matched — Ready for Payment"}})

    await log_audit(current_user, f"PAYMENT_{'APPROVED' if payload.approved else 'REJECTED'}", "Payments", "Payment", pay_id, reason=payload.remarks)
    updated = await db["payments"].find_one({"id": pay_id})
    updated.pop("_id", None)
    return updated


@router.put("/payments/{pay_id}/settle")
async def settle_payment(
    pay_id: str,
    payload: PaymentSettlementInput,
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Management/Admin", "System Administrator"])),
):
    """Requires authorized bank reference number before marking payment Settled."""
    if len(payload.bank_reference_number.strip()) < 4:
        raise HTTPException(status_code=400, detail="Valid bank transaction / UTR / Cheque reference is mandatory for settlement")
    db = get_db()
    pay = await db["payments"].find_one({"id": pay_id})
    if not pay:
        raise HTTPException(status_code=404, detail="Payment not found")
    if pay["status"] != "Approved — Ready for Settlement":
        raise HTTPException(status_code=400, detail="Payment must be approved before recording settlement")

    await db["payments"].update_one(
        {"id": pay_id},
        {
            "$set": {
                "status": "Settled",
                "bank_reference_number": payload.bank_reference_number.strip(),
                "settlement_date": payload.settlement_date,
                "settled_by": current_user["full_name"],
                "settled_at": utc_now_iso(),
                "settlement_remarks": payload.remarks or "",
            }
        },
    )
    inv = await db["invoices"].find_one({"id": pay["invoice_id"]})
    if inv:
        new_paid = round(float(inv.get("paid_amount", 0)) + float(pay["amount"]), 2)
        new_inv_status = "Paid" if new_paid >= float(inv["payable_amount"]) - 0.01 else "Partially Paid"
        await db["invoices"].update_one(
            {"id": inv["id"]},
            {"$set": {"paid_amount": new_paid, "status": new_inv_status, "updated_at": utc_now_iso()}},
        )

    # Convert Committed Budget -> Actual Expenditure
    if pay.get("budget_id"):
        await post_budget_txn(pay["budget_id"], "RELEASE_COMMIT", float(pay["amount"]), "Payment", pay_id, current_user, f"Settled {pay_id} ({payload.bank_reference_number})")
        await post_budget_txn(pay["budget_id"], "ACTUAL_SPEND", float(pay["amount"]), "Payment", pay_id, current_user, f"Payment settled ({payload.bank_reference_number})")

    # Update PO paid_value & close PO if fully delivered & paid
    po = await db["purchase_orders"].find_one({"id": pay["po_id"]})
    if po:
        new_po_paid = round(float(po.get("paid_value", 0)) + float(pay["amount"]), 2)
        updates: Dict[str, Any] = {"paid_value": new_po_paid, "updated_at": utc_now_iso()}
        if po["status"] == "Fully Delivered" and new_po_paid >= float(po["total_amount"]) * 0.95:
            updates["status"] = "Closed"
        await db["purchase_orders"].update_one(
            {"id": po["id"]},
            {
                "$set": updates,
                "$push": {"timeline": {"status": updates.get("status", "Payment Recorded"), "actor": current_user["full_name"], "timestamp": utc_now_iso(), "note": f"Settled {pay_id} (Ref: {payload.bank_reference_number})"}},
            },
        )

    await log_audit(current_user, "PAYMENT_SETTLED", "Payments", "Payment", pay_id, new_value={"bank_ref": payload.bank_reference_number, "amount": pay["amount"]}, reason=payload.remarks)
    updated = await db["payments"].find_one({"id": pay_id})
    updated.pop("_id", None)
    return updated
