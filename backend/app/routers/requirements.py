from decimal import Decimal
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.config import settings
from app.core.database import get_db, transactional
from app.core.security import (
    enforce_segregation_of_duties,
    get_current_user,
    get_effective_roles,
    get_user_assigned_departments,
    is_pure_requester,
    require_requirement_scope,
    require_roles,
)
from app.core.validation import (
    check_idempotency,
    dec,
    dec_num,
    parse_quantity,
    resolve_uom,
    save_idempotency,
    validate_meaningful_text,
    validate_required_by_date,
)
from app.routers.admin import validate_requirement_attachments
from app.routers.inventory import (
    authorized_store_ids,
    compute_store_available,
    post_stock_ledger,
    require_store_access,
)

router = APIRouter(prefix="/api/requirements", tags=["Requirements & Stock Check"])


class RequirementLineCreate(BaseModel):
    id: Optional[str] = None
    item_id: Optional[str] = None
    item_name: str = ""
    category: Optional[str] = None
    item_type: Optional[str] = None
    description: str = ""
    quantity: Any = 0
    unit_of_measurement: Optional[str] = None


class RequirementCreate(BaseModel):
    item_id: Optional[str] = None
    item_name: str = ""
    category: str = ""
    item_type: str = "Consumable"
    description: str = ""
    quantity: Any = 0
    unit_of_measurement: str = "Nos"
    purpose: str = ""
    required_by_date: str = ""
    priority: str = "Normal"
    estimated_unit_cost: Optional[float] = 0.0
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    preferred_store_id: Optional[str] = None
    is_planned: bool = False
    app_reference_id: Optional[str] = None
    unplanned_reason: Optional[str] = ""
    attachments: Optional[List[Dict[str, Any]]] = None
    submit_immediately: bool = True
    expected_revision: Optional[int] = None
    idempotency_key: Optional[str] = None
    lines: Optional[List[RequirementLineCreate]] = None


class LineDecision(BaseModel):
    line_id: str
    decision: str  # Approve, Reject, Return
    approved_qty: Optional[Any] = None
    reason: str = ""


class RequirementReview(BaseModel):
    decision: str = "Approve"  # Approve, Reject, Return, Cancel
    reason: str = ""
    expected_revision: Optional[int] = None
    line_decisions: Optional[List[LineDecision]] = None


class RequirementCancel(BaseModel):
    reason: str
    expected_revision: Optional[int] = None


class ShortCloseRequest(BaseModel):
    line_id: Optional[str] = None
    quantity: Optional[Any] = None
    reason: str
    expected_revision: Optional[int] = None


class StockCheckAction(BaseModel):
    store_id: str
    line_id: Optional[str] = None
    action: str = "issue"  # issue, reserve, propose_substitute
    issue_qty: Any = None
    substitute_item_id: Optional[str] = None
    is_returnable: bool = False
    expected_return_date: Optional[str] = None
    handover_condition: str = "Good"
    alternate_recipient_id: Optional[str] = None
    alternate_recipient_auth_note: Optional[str] = ""
    remarks: Optional[str] = ""
    idempotency_key: Optional[str] = None


class IssueReservedRequest(BaseModel):
    line_id: Optional[str] = None
    issue_qty: Any = None
    expected_return_date: Optional[str] = None
    handover_condition: str = "Good"
    alternate_recipient_id: Optional[str] = None
    alternate_recipient_auth_note: Optional[str] = ""
    remarks: Optional[str] = ""
    idempotency_key: Optional[str] = None


class ReleaseReservationRequest(BaseModel):
    line_id: Optional[str] = None
    quantity: Any = None
    reason: str
    idempotency_key: Optional[str] = None


class SubstituteDecision(BaseModel):
    accepted: bool
    remarks: str = ""


class ReceiptReport(BaseModel):
    received_qty: Any
    accepted_qty: Any = None
    condition: str = "Good"  # Good, Damaged, Wrong Item
    discrepancy_type: Optional[str] = None
    remarks: str = ""
    idempotency_key: Optional[str] = None


class DiscrepancyReview(BaseModel):
    action: str  # request_reconfirmation, resolve_found_delivered, resolve_corrective_reversal, keep_open
    remarks: str
    quantity: Any = None
    evidence_ref: Optional[str] = ""


def _get_requirement_line(requirement: Dict[str, Any], line_id: Optional[str]) -> Dict[str, Any]:
    lines = requirement.get("lines") or []
    if not lines:
        if line_id:
            raise HTTPException(status_code=404, detail="Requirement line not found")
        return requirement
    if len(lines) > 1 and not line_id:
        raise HTTPException(status_code=400, detail="Select a requirement line for this action")
    line = next((row for row in lines if row.get("id") == line_id), None) if line_id else lines[0]
    if not line:
        raise HTTPException(status_code=404, detail="Requirement line not found")
    return line


def _replace_requirement_line(requirement: Dict[str, Any], line_id: str, changes: Dict[str, Any]) -> List[Dict[str, Any]]:
    updated = []
    for row in requirement.get("lines") or []:
        item = dict(row)
        if item.get("id") == line_id:
            item.update(changes)
        updated.append(item)
    return updated


def _line_header_totals(lines: List[Dict[str, Any]]) -> Dict[str, float]:
    return {
        "quantity": dec_num(sum((dec(l.get("quantity", 0)) for l in lines), Decimal("0")), 3),
        "approved_qty": dec_num(sum((dec(l.get("approved_qty", 0)) for l in lines), Decimal("0")), 3),
        "issued_qty": dec_num(sum((dec(l.get("issued_qty", 0)) for l in lines), Decimal("0")), 3),
        "reserved_qty": dec_num(sum((dec(l.get("reserved_qty", 0)) for l in lines), Decimal("0")), 3),
        "short_closed_qty": dec_num(sum((dec(l.get("short_closed_qty", 0)) for l in lines), Decimal("0")), 3),
        "acknowledged_qty": dec_num(sum((dec(l.get("acknowledged_qty", 0)) for l in lines), Decimal("0")), 3),
        "pending_ack_qty": dec_num(sum((dec(l.get("pending_ack_qty", 0)) for l in lines), Decimal("0")), 3),
        "disputed_qty": dec_num(sum((dec(l.get("disputed_qty", 0)) for l in lines), Decimal("0")), 3),
        "outstanding_qty": dec_num(sum((dec(l.get("outstanding_qty", 0)) for l in lines), Decimal("0")), 3),
    }


def _derive_line_status(line: Dict[str, Any]) -> str:
    if line.get("item_type") == "Service":
        return "External / Service Pending"
    if not line.get("item_id") and line.get("classification_status") == "Pending Review":
        return "Pending Classification"
    outstanding = dec(line.get("outstanding_qty", 0))
    reserved = dec(line.get("reserved_qty", 0))
    issued = dec(line.get("issued_qty", 0))
    short_closed = dec(line.get("short_closed_qty", 0))
    pending_ack = dec(line.get("pending_ack_qty", 0))
    disputed = dec(line.get("disputed_qty", 0))
    approved = dec(line.get("approved_qty", 0))

    if disputed > 0:
        return "Receipt Discrepancy - Under Review"
    if outstanding == 0 and reserved == 0 and pending_ack == 0 and disputed == 0:
        if approved > 0 and issued == 0 and short_closed >= approved:
            return "Cancelled"
        if approved > 0 and issued > 0:
            return "Fulfilled"
        return line.get("status") or "Stock Check"
    if outstanding == 0 and pending_ack > 0:
        return "Issued - Awaiting Acknowledgement"
    if reserved > 0 and issued == 0:
        return "Stock Reserved" if reserved >= outstanding else "Partially Reserved"
    if outstanding == 0 and reserved > 0:
        return "Stock Reserved"
    if issued > 0 or short_closed > 0:
        return "Partially Fulfilled"
    return line.get("status") or "Stock Check"


def _header_status_from_lines(lines: List[Dict[str, Any]], current_status: str) -> str:
    if not lines:
        return current_status
    statuses = [line.get("status") for line in lines]
    if any(dec(line.get("disputed_qty", 0)) > 0 or line.get("receipt_status") == "Discrepancy - Under Review" for line in lines):
        return "Receipt Discrepancy - Under Review"
    if all(s == "Fulfilled" for s in statuses):
        return "Fulfilled"
    if all(s == "Cancelled" for s in statuses):
        return "Cancelled"
    if all(s == "Rejected" for s in statuses):
        return "Rejected"
    has_issued_or_sc = any(
        dec(line.get("issued_qty", 0)) > 0 or dec(line.get("short_closed_qty", 0)) > 0
        for line in lines
    )
    has_reserved = any(dec(line.get("reserved_qty", 0)) > 0 for line in lines)
    if all(dec(line.get("outstanding_qty", 0)) == 0 for line in lines):
        if any(dec(line.get("pending_ack_qty", 0)) > 0 or line.get("status") == "Issued - Awaiting Acknowledgement" for line in lines):
            return "Issued - Awaiting Acknowledgement"
        if has_reserved:
            return "Stock Reserved"
        if has_issued_or_sc:
            return "Fulfilled"
        return current_status
    if has_reserved and not has_issued_or_sc:
        if all(dec(line.get("reserved_qty", 0)) >= dec(line.get("outstanding_qty", 0)) for line in lines if dec(line.get("outstanding_qty", 0)) > 0):
            return "Stock Reserved"
        return "Partially Reserved"
    if has_issued_or_sc:
        return "Partially Fulfilled"
    if all(s == "Pending Classification" for s in statuses):
        return "Pending Classification"
    if all(s == "External / Service Pending" for s in statuses):
        return "External / Service Pending"
    if all(s == "Pending Stock" for s in statuses):
        return "Pending Stock"
    if all(s == "Stock Check" for s in statuses):
        return "Stock Check"
    return "Partially Fulfilled"


def _safe_requirement_response(document: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(document)
    result.pop("_id", None)
    lines = result.get("lines") or []
    uoms = sorted({str(l.get("unit_of_measurement") or "").strip() for l in lines if l.get("unit_of_measurement")})
    if not uoms and result.get("unit_of_measurement"):
        uoms = [str(result["unit_of_measurement"]).strip()]
    result["line_count"] = len(lines) if lines else 1
    result["uom_list"] = uoms
    result["has_mixed_uoms"] = len(uoms) > 1
    if is_pure_requester(user):
        for key in (
            "estimated_unit_cost", "estimated_total_cost", "pr_ids",
            "pr_linked_qty", "preferred_store_id", "reserved_store_id",
        ):
            result.pop(key, None)
        if result.get("lines"):
            restricted_line_fields = {
                "reserved_store_id", "preferred_store_id", "store_id",
                "store_balances", "estimated_unit_cost", "estimated_total_cost",
            }
            result["lines"] = [
                {key: value for key, value in line.items() if key not in restricted_line_fields}
                for line in result["lines"]
            ]
        proposal = result.get("substitute_proposal")
        if proposal:
            result["substitute_proposal"] = {
                key: value for key, value in proposal.items()
                if key not in {"store_id", "available_qty"}
            }
        if result.get("timeline"):
            safe_timeline = []
            for entry in result["timeline"]:
                safe_entry = dict(entry)
                note = str(safe_entry.get("note", ""))
                if "STR-" in note:
                    safe_entry["note"] = "Store stock action recorded."
                safe_timeline.append(safe_entry)
            result["timeline"] = safe_timeline
    return result


async def _require_requirement_access(db: Any, user: Dict[str, Any], requirement: Dict[str, Any]) -> None:
    require_requirement_scope(user, requirement)
    roles = set(get_effective_roles(user))
    if "Store Manager" not in roles or roles.intersection({"System Administrator", "Management/Admin", "Principal", "Department Head (HOD)"}):
        return
    if user.get("id") == requirement.get("requester_id"):
        return
    scope = await authorized_store_ids(db, user)
    if scope is None:
        return
    if not scope:
        raise HTTPException(status_code=404, detail="Requirement not found")
    linked_stores = {requirement.get("preferred_store_id"), requirement.get("reserved_store_id")}
    line_item_ids = set()
    for line in requirement.get("lines") or []:
        linked_stores.add(line.get("reserved_store_id"))
        if line.get("item_id"):
            line_item_ids.add(line["item_id"])
    if linked_stores.intersection(scope):
        return
    if requirement.get("item_id"):
        line_item_ids.add(requirement["item_id"])
    if not line_item_ids:
        return
    for item_id in line_item_ids:
        item = await db["inventory_items"].find_one({"id": item_id})
        if item and set((item.get("store_balances") or {}).keys()).intersection(scope):
            return
    raise HTTPException(status_code=404, detail="Requirement not found")


def _require_requirement_reader(user: Dict[str, Any]) -> None:
    roles = set(get_effective_roles(user))
    if not roles.intersection({"Requester", "Department Head (HOD)", "Store Manager", "Principal", "Management/Admin", "System Administrator"}):
        raise HTTPException(status_code=403, detail="Requirement access is restricted to assigned roles")


def _check_expected_revision(req: Dict[str, Any], expected_revision: Optional[int]) -> None:
    if expected_revision is None:
        return
    current = int(req.get("revision", 1))
    if current != expected_revision:
        raise HTTPException(
            status_code=409,
            detail=f"This requirement was updated by another session (current revision {current}, expected {expected_revision}). Refresh and try again.",
        )


def _line_routing_after_approval(line: Dict[str, Any]) -> str:
    if line.get("item_type") == "Service":
        return "External / Service Pending"
    if not line.get("item_id") or line.get("item_type") == "Unclassified" or line.get("classification_status") == "Pending Review":
        return "Pending Classification"
    return "Stock Check"


async def _sync_requirement_receipt_state(db: Any, req_id: str, now: str) -> Dict[str, Any]:
    """Recompute per-line and header K/P/D/I/O quantities strictly from stock_issues."""
    req = await db["requirements"].find_one({"id": req_id})
    issues = await db["stock_issues"].find({"reference_type": "Requirement", "reference_id": req_id}).to_list(500)
    lines = list(req.get("lines") or [])
    if lines:
        new_lines = []
        for line in lines:
            l_copy = dict(line)
            l_id = l_copy.get("id")
            l_issues = [i for i in issues if i.get("requirement_line_id") == l_id]
            if l_issues:
                ack_qty = sum((dec(i.get("acknowledged_qty", 0)) for i in l_issues), Decimal("0"))
                pend_qty = sum((dec(i.get("pending_ack_qty", 0)) for i in l_issues), Decimal("0"))
                disp_qty = sum((dec(i.get("disputed_qty", 0)) for i in l_issues), Decimal("0"))
                eff_iss = sum((dec(i.get("effective_issued_qty", i.get("quantity", 0))) for i in l_issues), Decimal("0"))
                l_copy["acknowledged_qty"] = dec_num(ack_qty, 3)
                l_copy["pending_ack_qty"] = dec_num(pend_qty, 3)
                l_copy["disputed_qty"] = dec_num(disp_qty, 3)
                l_copy["issued_qty"] = dec_num(eff_iss, 3)
                approved = dec(l_copy.get("approved_qty", l_copy.get("quantity", 0)))
                short_closed = dec(l_copy.get("short_closed_qty", 0))
                l_copy["outstanding_qty"] = dec_num(max(Decimal("0"), approved - eff_iss - short_closed), 3)
                if disp_qty > 0:
                    l_copy["receipt_status"] = "Discrepancy - Under Review"
                elif pend_qty > 0 and ack_qty > 0:
                    l_copy["receipt_status"] = "Partially Acknowledged"
                elif pend_qty > 0:
                    l_copy["receipt_status"] = "Awaiting Acknowledgement"
                elif eff_iss > 0 and ack_qty >= eff_iss:
                    l_copy["receipt_status"] = "Acknowledged"
                l_copy["status"] = _derive_line_status(l_copy)
            new_lines.append(l_copy)
        totals = _line_header_totals(new_lines)
        header_status = _header_status_from_lines(new_lines, req["status"])
        all_disp = any(dec(l.get("disputed_qty", 0)) > 0 for l in new_lines)
        all_pend = any(dec(l.get("pending_ack_qty", 0)) > 0 for l in new_lines)
        hdr_receipt = (
            "Discrepancy - Under Review" if all_disp
            else ("Awaiting Acknowledgement" if all_pend else ("Acknowledged" if totals["acknowledged_qty"] > 0 else req.get("receipt_status", "Not Applicable")))
        )
        await db["requirements"].update_one(
            {"id": req_id},
            {"$set": {**totals, "lines": new_lines, "status": header_status, "receipt_status": hdr_receipt, "updated_at": now}},
        )
    else:
        ack_qty = sum((dec(i.get("acknowledged_qty", 0)) for i in issues), Decimal("0"))
        pend_qty = sum((dec(i.get("pending_ack_qty", 0)) for i in issues), Decimal("0"))
        disp_qty = sum((dec(i.get("disputed_qty", 0)) for i in issues), Decimal("0"))
        eff_iss = sum((dec(i.get("effective_issued_qty", i.get("quantity", 0))) for i in issues), Decimal("0"))
        approved = dec(req.get("approved_qty", req.get("quantity", 0)))
        short_closed = dec(req.get("short_closed_qty", 0))
        outstanding = max(Decimal("0"), approved - eff_iss - short_closed)
        hdr_receipt = (
            "Discrepancy - Under Review" if disp_qty > 0
            else ("Awaiting Acknowledgement" if pend_qty > 0 else ("Acknowledged" if eff_iss > 0 and ack_qty >= eff_iss else "Not Applicable"))
        )
        new_status = req["status"]
        if disp_qty > 0:
            new_status = "Receipt Discrepancy - Under Review"
        elif outstanding == 0 and dec(req.get("reserved_qty", 0)) == 0 and pend_qty == 0 and disp_qty == 0:
            new_status = "Fulfilled"
        elif outstanding == 0 and pend_qty > 0:
            new_status = "Issued - Awaiting Acknowledgement"
        await db["requirements"].update_one(
            {"id": req_id},
            {"$set": {
                "issued_qty": dec_num(eff_iss, 3),
                "acknowledged_qty": dec_num(ack_qty, 3),
                "pending_ack_qty": dec_num(pend_qty, 3),
                "disputed_qty": dec_num(disp_qty, 3),
                "outstanding_qty": dec_num(outstanding, 3),
                "receipt_status": hdr_receipt,
                "status": new_status,
                "updated_at": now,
            }},
        )
    return await db["requirements"].find_one({"id": req_id})


async def _post_internal_issue(
    db: Any,
    *,
    req: Dict[str, Any],
    line: Dict[str, Any],
    item: Dict[str, Any],
    store_id: str,
    qty: Decimal,
    consume_reserved: Decimal,
    actor: Dict[str, Any],
    handover_condition: str,
    expected_return_date: Optional[str],
    alternate_recipient_id: Optional[str],
    alternate_recipient_auth_note: Optional[str],
    remarks: str,
) -> Dict[str, Any]:
    """Single transactional issuance service used by BOTH direct issue and reserved handover."""
    req_id = req["id"]
    uom_code = resolve_uom(line.get("unit_of_measurement", item.get("unit_of_measurement", "Nos")))["code"]
    if handover_condition not in {"Good", "Fair"}:
        raise HTTPException(status_code=400, detail="Handover condition must be Good or Fair")

    alt_user = None
    if alternate_recipient_id:
        alt_user = await db["users"].find_one({"id": alternate_recipient_id, "is_active": {"$ne": False}})
        if not alt_user:
            raise HTTPException(status_code=404, detail="Authorized alternate recipient not found")
        if alt_user["id"] == actor["id"]:
            raise HTTPException(status_code=403, detail="Issuer cannot be designated as the alternate recipient")
        validate_meaningful_text(
            alternate_recipient_auth_note, "Alternate recipient authorization note", required=True, max_length=500,
        )

    issue_id = await next_sequence_code("ISS", include_year=True, pad=5)
    extra: Dict[str, Any] = {
        "issue_id": issue_id,
        "department_name": req["department_name"],
        "issued_to_name": req["requester_name"],
        "requirement_line_id": line.get("id"),
    }
    if consume_reserved > Decimal("0"):
        extra["consume_reserved"] = dec_num(consume_reserved, 3)

    await post_stock_ledger(
        item_id=item["id"],
        store_id=store_id,
        txn_type="STOCK_OUT",
        qty_delta=-qty,
        actor=actor,
        reference_type="Requirement",
        reference_id=req_id,
        remarks=f"Internal issue {issue_id} for {req_id} ({line.get('id', '')}): {remarks}",
        extra=extra,
    )

    qty_num = dec_num(qty, 3)
    is_ret = line.get("item_type", req.get("item_type")) == "Returnable"
    now = utc_now_iso()
    issue_doc = {
        "id": issue_id,
        "issue_number": issue_id,
        "item_id": item["id"],
        "item_name": item["name"],
        "store_id": store_id,
        "unit_of_measurement": uom_code,
        "quantity": qty_num,
        "effective_issued_qty": qty_num,
        "returned_qty": 0.0,
        "is_returnable": is_ret,
        "expected_return_date": expected_return_date if is_ret else None,
        "handover_condition": handover_condition,
        "department_name": req["department_name"],
        "issued_to_name": req["requester_name"],
        "issued_to_id": req.get("requester_id"),
        "alternate_recipient_id": alt_user["id"] if alt_user else None,
        "alternate_recipient_name": alt_user["full_name"] if alt_user else None,
        "alternate_recipient_auth_note": (alternate_recipient_auth_note or "").strip() if alt_user else "",
        "reference_type": "Requirement",
        "reference_id": req_id,
        "requirement_line_id": line.get("id"),
        "status": "Pending Return" if is_ret else "Issued",
        "receipt_status": "Awaiting Acknowledgement",
        "acknowledged_qty": 0.0,
        "pending_ack_qty": qty_num,
        "disputed_qty": 0.0,
        "issued_by": actor["full_name"],
        "issued_by_id": actor["id"],
        "issued_at": now,
        "from_reservation": consume_reserved > Decimal("0"),
        "version": 1,
    }
    await db["stock_issues"].insert_one(issue_doc)

    new_issued = dec(line.get("issued_qty", req.get("issued_qty", 0))) + qty
    new_reserved = max(Decimal("0"), dec(line.get("reserved_qty", req.get("reserved_qty", 0))) - consume_reserved)
    new_pending_ack = dec(line.get("pending_ack_qty", req.get("pending_ack_qty", 0))) + qty
    approved_qty = dec(line.get("approved_qty", line.get("quantity", 0)))
    short_closed = dec(line.get("short_closed_qty", 0))
    new_outstanding = max(Decimal("0"), approved_qty - new_issued - short_closed)

    push_ops: Dict[str, Any] = {
        "issue_ids": issue_id,
        "timeline": {
            "status": "Issued - Awaiting Acknowledgement" if new_outstanding == 0 else "Partially Fulfilled",
            "actor": actor["full_name"],
            "timestamp": now,
            "note": f"Handed over {qty_num} {uom_code} ({issue_id}) from {store_id}. Unissued demand remaining: {dec_num(new_outstanding, 3)}.",
        },
    }
    if alt_user:
        await db["requirements"].update_one(
            {"id": req_id},
            {"$addToSet": {"designated_recipient_ids": alt_user["id"]}},
        )

    if req.get("lines"):
        updated_line_fields = {
            "issued_qty": dec_num(new_issued, 3),
            "reserved_qty": dec_num(new_reserved, 3),
            "pending_ack_qty": dec_num(new_pending_ack, 3),
            "outstanding_qty": dec_num(new_outstanding, 3),
            "receipt_status": "Awaiting Acknowledgement",
        }
        line_snapshot = {**line, **updated_line_fields}
        updated_line_fields["status"] = _derive_line_status(line_snapshot)
        updated_lines = _replace_requirement_line(req, line["id"], updated_line_fields)
        totals = _line_header_totals(updated_lines)
        new_status = _header_status_from_lines(updated_lines, req["status"])
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {
                    **totals,
                    "lines": updated_lines,
                    "status": new_status,
                    "receipt_status": "Awaiting Acknowledgement" if new_status != "Receipt Discrepancy - Under Review" else "Discrepancy - Under Review",
                    "updated_at": now,
                },
                "$push": push_ops,
            },
        )
    else:
        new_status = "Issued - Awaiting Acknowledgement" if new_outstanding == 0 else "Partially Fulfilled"
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {
                    "item_id": item["id"],
                    "issued_qty": dec_num(new_issued, 3),
                    "reserved_qty": dec_num(new_reserved, 3),
                    "pending_ack_qty": dec_num(new_pending_ack, 3),
                    "outstanding_qty": dec_num(new_outstanding, 3),
                    "receipt_status": "Awaiting Acknowledgement",
                    "status": new_status,
                    "updated_at": now,
                },
                "$push": push_ops,
            },
        )

    await log_audit(
        actor, "STOCK_ISSUED_FOR_REQ", "Requirements", "Requirement", req_id,
        new_value={"issue_id": issue_id, "issued_qty": qty_num, "outstanding_qty": dec_num(new_outstanding, 3), "from_reservation": consume_reserved > Decimal("0")},
        reason=remarks,
    )
    recipient_targets = [req["requester_id"]]
    if alt_user:
        recipient_targets.append(alt_user["id"])
    await create_notification(
        title=f"Confirm Receipt: {req_id} ({issue_id})",
        message=f"{qty_num} {uom_code} of {item['name']} has been handed over. Please confirm physical receipt.",
        category="Receipt",
        severity="info",
        target_user_ids=list(dict.fromkeys(recipient_targets)),
        entity_type="StockIssue",
        entity_id=issue_id,
        action_url="/requirements?receipt=pending",
    )
    return issue_doc


@router.get("")
async def list_requirements(
    status: Optional[str] = Query(None),
    department_id: Optional[str] = Query(None),
    for_procurement_only: bool = Query(False),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    _require_requirement_reader(current_user)
    filt: Dict[str, Any] = {}
    if status:
        filt["status"] = status
    if department_id:
        filt["department_id"] = department_id
    if for_procurement_only:
        filt["status"] = {"$in": ["Partially Fulfilled", "Procurement Required"]}

    docs = await db["requirements"].find(filt).sort("created_at", -1).to_list(500)
    roles = set(get_effective_roles(current_user))
    scoped_docs = []
    for document in docs:
        try:
            await _require_requirement_access(db, current_user, document)
            scoped_docs.append(document)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
    return [_safe_requirement_response(d, current_user) for d in scoped_docs]


@router.get("/{req_id}")
async def get_requirement(req_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    _require_requirement_reader(current_user)
    doc = await db["requirements"].find_one({"id": req_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, doc)
    return _safe_requirement_response(doc, current_user)


async def _build_canonical_lines(
    db: Any,
    requested_lines: List[RequirementLineCreate],
    current_user: Dict[str, Any],
    *,
    req_id_prefix: str,
    existing_lines: Optional[List[Dict[str, Any]]] = None,
    initial_status: str = "Draft",
    start_seq: int = 1,
) -> tuple[List[Dict[str, Any]], int]:
    if not requested_lines:
        raise HTTPException(status_code=400, detail="A requirement must contain at least one line")
    if len(requested_lines) > settings.MAX_REQUIREMENT_LINES:
        raise HTTPException(
            status_code=400,
            detail=f"A requirement cannot exceed {settings.MAX_REQUIREMENT_LINES} lines",
        )
    existing_by_id = {row.get("id"): row for row in (existing_lines or []) if row.get("id")}
    pure_req = is_pure_requester(current_user)
    canonical_lines: List[Dict[str, Any]] = []
    next_seq = start_seq

    for index, line in enumerate(requested_lines, 1):
        item = None
        if line.item_id:
            item = await db["inventory_items"].find_one({"id": line.item_id, "is_active": {"$ne": False}})
            if not item:
                raise HTTPException(status_code=400, detail=f"Line {index}: selected catalogue item '{line.item_id}' is unavailable")
            uom_entry = resolve_uom(item.get("unit_of_measurement", "Nos"))
            name = item.get("name", "").strip()
            category = item.get("category", "Unclassified")
            item_type = item.get("item_type", "Consumable")
            classification_status = "Confirmed"
        else:
            name = validate_meaningful_text(line.item_name, f"Line {index} item description", required=True, max_length=200)
            uom_entry = resolve_uom(line.unit_of_measurement or "Nos")
            category = "Unclassified" if pure_req else validate_meaningful_text(line.category or "Unclassified", f"Line {index} category", required=True, max_length=100)
            item_type = "Unclassified" if pure_req else validate_meaningful_text(line.item_type or "Unclassified", f"Line {index} type", required=True, max_length=60)
            classification_status = "Pending Review"

        qty = parse_quantity(line.quantity, uom_entry["code"], field_label=f"Line {index} quantity")
        desc = validate_meaningful_text(line.description, f"Line {index} specification", required=False, max_length=2000, multiline=True)

        # Preserve stable immutable line ID on edit/delete
        if line.id and line.id in existing_by_id:
            stable_id = line.id
        else:
            stable_id = f"{req_id_prefix}-L{next_seq:03d}"
            next_seq += 1

        qty_num = dec_num(qty, 3)
        canonical_lines.append({
            "id": stable_id,
            "line_number": index,
            "item_id": item.get("id") if item else None,
            "item_name": name,
            "category": category,
            "item_type": item_type,
            "description": desc,
            "quantity": qty_num,
            "approved_qty": 0.0,
            "unit_of_measurement": uom_entry["code"],
            "status": initial_status,
            "issued_qty": 0.0,
            "reserved_qty": 0.0,
            "short_closed_qty": 0.0,
            "acknowledged_qty": 0.0,
            "pending_ack_qty": 0.0,
            "disputed_qty": 0.0,
            "outstanding_qty": 0.0,
            "classification_status": classification_status,
            "version": 1,
        })
    return canonical_lines, next_seq


@router.post("")
@transactional
async def create_requirement(
    payload: RequirementCreate,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="create_requirement",
        resource_id="new", idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached

    if payload.priority not in {"Low", "Normal", "High", "Urgent", "Emergency"}:
        raise HTTPException(status_code=400, detail="Priority is invalid")
    if payload.submit_immediately:
        validate_required_by_date(payload.required_by_date)
    elif payload.required_by_date:
        validate_required_by_date(payload.required_by_date)

    purpose = validate_meaningful_text(payload.purpose, "Purpose", required=False, max_length=1000)
    requested_lines = payload.lines if payload.lines is not None else [RequirementLineCreate(
        item_id=payload.item_id, item_name=payload.item_name, category=payload.category,
        item_type=payload.item_type, description=payload.description,
        quantity=payload.quantity, unit_of_measurement=payload.unit_of_measurement,
    )]
    req_id = await next_sequence_code("REQ", include_year=True, pad=5)
    initial_status = "Submitted" if payload.submit_immediately else "Draft"
    canonical_lines, next_line_seq = await _build_canonical_lines(
        db, requested_lines, current_user,
        req_id_prefix=req_id, initial_status=initial_status, start_seq=1,
    )
    await validate_requirement_attachments(db, payload.attachments or [], current_user)

    assigned_depts = get_user_assigned_departments(current_user)
    if is_pure_requester(current_user):
        dept_id = payload.department_id if (payload.department_id and payload.department_id in assigned_depts) else current_user.get("department_id", "DEP-GEN")
        if payload.department_id and payload.department_id not in assigned_depts:
            raise HTTPException(status_code=403, detail="Department is not assigned to this requester")
        dept_doc = await db["departments"].find_one({"id": dept_id})
        dept_name = (dept_doc or {}).get("name") or current_user.get("department_name", "General Administration")
    else:
        dept_id = payload.department_id or current_user.get("department_id", "DEP-GEN")
        dept_name = payload.department_name or current_user.get("department_name", "General Administration")

    first_line = canonical_lines[0]
    totals = _line_header_totals(canonical_lines)
    now = utc_now_iso()
    doc = {
        "id": req_id,
        "requirement_number": req_id,
        "requester_id": current_user["id"],
        "requester_name": current_user["full_name"],
        "department_id": dept_id,
        "department_name": dept_name,
        "lines": canonical_lines,
        "next_line_seq": next_line_seq,
        "item_id": first_line["item_id"] or "",
        "item_name": first_line["item_name"],
        "category": first_line["category"],
        "item_type": first_line["item_type"],
        "description": first_line["description"],
        "unit_of_measurement": first_line["unit_of_measurement"],
        **totals,
        "purpose": purpose,
        "required_by_date": payload.required_by_date,
        "priority": payload.priority,
        "estimated_unit_cost": 0.0,
        "estimated_total_cost": 0.0,
        "preferred_store_id": payload.preferred_store_id or "STR-CENTRAL",
        "is_planned": payload.is_planned,
        "app_reference_id": payload.app_reference_id or "",
        "unplanned_reason": payload.unplanned_reason or "",
        "attachments": payload.attachments or [],
        "status": initial_status,
        "receipt_status": "Not Applicable",
        "pr_linked_qty": 0.0,
        "pr_ids": [],
        "issue_ids": [],
        "designated_recipient_ids": [],
        "substitute_proposal": None,
        "revision": 1,
        "revisions": [],
        "timeline": [
            {
                "status": initial_status,
                "actor": current_user["full_name"],
                "timestamp": now,
                "note": "Requirement raised" if initial_status == "Submitted" else "Saved as draft",
            }
        ],
        "created_at": now,
        "updated_at": now,
    }
    await db["requirements"].insert_one(doc)
    await log_audit(current_user, "REQUIREMENT_CREATED", "Requirements", "Requirement", req_id, new_value=doc)

    if initial_status == "Submitted":
        await create_notification(
            title=f"New Requirement Submitted: {req_id}",
            message=f"{current_user['full_name']} ({dept_name}) submitted {len(canonical_lines)} requirement line(s).",
            category="Requirements",
            severity="warning" if payload.priority in ("Urgent", "Emergency") else "info",
            target_roles=["Department Head (HOD)", "Principal", "Management/Admin"],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements?review=pending",
        )
    response = _safe_requirement_response(doc, current_user)
    await save_idempotency(
        db, actor_id=current_user["id"], action="create_requirement",
        resource_id="new", idempotency_key=idem_key, payload=payload.model_dump(), response=response,
    )
    return response


@router.put("/{req_id}")
@transactional
async def update_draft_requirement(
    req_id: str,
    payload: RequirementCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    if req.get("requester_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="Only the requester can edit this requirement")
    if req.get("status") not in {"Draft", "Returned for Modification"}:
        raise HTTPException(status_code=409, detail="Only draft or returned requirements can be edited")
    _check_expected_revision(req, payload.expected_revision)

    validate_required_by_date(payload.required_by_date)
    if payload.priority not in {"Low", "Normal", "High", "Urgent", "Emergency"}:
        raise HTTPException(status_code=400, detail="Priority is invalid")
    purpose = validate_meaningful_text(payload.purpose, "Purpose", required=False, max_length=1000)

    requested_lines = payload.lines if payload.lines is not None else [RequirementLineCreate(
        item_id=payload.item_id, item_name=payload.item_name, category=payload.category,
        item_type=payload.item_type, description=payload.description,
        quantity=payload.quantity, unit_of_measurement=payload.unit_of_measurement,
    )]
    existing_lines = req.get("lines") or []
    start_seq = int(req.get("next_line_seq", len(existing_lines) + 1))
    canonical_lines, next_line_seq = await _build_canonical_lines(
        db, requested_lines, current_user,
        req_id_prefix=req_id, existing_lines=existing_lines,
        initial_status=req["status"], start_seq=start_seq,
    )
    await validate_requirement_attachments(db, payload.attachments or [], current_user, req.get("attachments") or [])

    first_line = canonical_lines[0]
    revision = int(req.get("revision", 1))
    now = utc_now_iso()
    previous_revision = {key: req.get(key) for key in (
        "status", "department_id", "department_name", "lines", "item_id", "item_name",
        "category", "item_type", "description", "quantity", "unit_of_measurement",
        "purpose", "required_by_date", "priority", "attachments", "updated_at",
    )}
    previous_revision.update({"revision": revision, "captured_at": now, "captured_by_id": current_user["id"]})

    totals = _line_header_totals(canonical_lines)
    next_status = req["status"]
    note = "Requirement revised" if next_status == "Draft" else "Returned requirement revised; ready to resubmit"
    timeline_entry = {"status": next_status, "actor": current_user["full_name"], "timestamp": now, "note": note}
    await db["requirements"].update_one({"id": req_id}, {
        "$set": {
            **totals,
            "lines": canonical_lines,
            "next_line_seq": next_line_seq,
            "item_id": first_line["item_id"] or "",
            "item_name": first_line["item_name"],
            "category": first_line["category"],
            "item_type": first_line["item_type"],
            "description": first_line["description"],
            "unit_of_measurement": first_line["unit_of_measurement"],
            "purpose": purpose,
            "required_by_date": payload.required_by_date,
            "priority": payload.priority,
            "attachments": payload.attachments or [],
            "revision": revision + 1,
            "updated_at": now,
        },
        "$push": {"revisions": previous_revision, "timeline": timeline_entry},
    })
    await log_audit(
        current_user, "REQUIREMENT_UPDATED", "Requirements", "Requirement", req_id,
        previous_value={"revision": revision, "status": req["status"]},
        new_value={"revision": revision + 1, "status": next_status},
    )
    updated = await db["requirements"].find_one({"id": req_id})
    return _safe_requirement_response(updated, current_user)


@router.put("/{req_id}/submit")
@transactional
async def submit_requirement(
    req_id: str,
    expected_revision: Optional[int] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    if req["status"] not in ("Draft", "Returned for Modification"):
        raise HTTPException(status_code=400, detail=f"Cannot submit requirement in '{req['status']}' status")
    if req["requester_id"] != current_user["id"] and not set(get_effective_roles(current_user)).intersection({"System Administrator", "Management/Admin"}):
        raise HTTPException(status_code=403, detail="Only the requester can submit this draft")
    _check_expected_revision(req, expected_revision)

    validate_required_by_date(req.get("required_by_date", ""))
    lines = req.get("lines") or []
    if not lines:
        raise HTTPException(status_code=400, detail="Requirement must contain at least one line")
    for line in lines:
        if line.get("item_id"):
            item = await db["inventory_items"].find_one({"id": line["item_id"], "is_active": {"$ne": False}})
            if not item:
                raise HTTPException(status_code=400, detail=f"Line {line.get('line_number', '?')}: catalogue item is no longer active")
        parse_quantity(line.get("quantity", 0), line.get("unit_of_measurement", "Nos"), field_label=f"Line {line.get('line_number', '?')} quantity")

    now = utc_now_iso()
    tl_entry = {
        "status": "Submitted",
        "actor": current_user["full_name"],
        "timestamp": now,
        "note": "Submitted for HOD review",
    }
    submitted_lines = [{**line, "status": "Submitted"} for line in lines]
    await db["requirements"].update_one(
        {"id": req_id},
        {"$set": {"status": "Submitted", "lines": submitted_lines, "updated_at": now}, "$push": {"timeline": tl_entry}},
    )
    await log_audit(current_user, "REQUIREMENT_SUBMITTED", "Requirements", "Requirement", req_id, previous_value=req["status"], new_value="Submitted")
    await create_notification(
        title=f"Requirement Awaiting Review: {req_id}",
        message=f"{len(submitted_lines)} line(s) submitted for HOD approval.",
        category="Requirements",
        severity="info",
        target_roles=["Department Head (HOD)", "Principal"],
        entity_type="Requirement",
        entity_id=req_id,
        action_url="/requirements?review=pending",
    )
    updated = await db["requirements"].find_one({"id": req_id})
    return _safe_requirement_response(updated, current_user)


@router.put("/{req_id}/review")
@transactional
async def review_requirement(
    req_id: str,
    payload: RequirementReview,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Department Head (HOD)", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    require_requirement_scope(current_user, req)
    _check_expected_revision(req, payload.expected_revision)

    if payload.decision not in {"Approve", "Reject", "Return", "Cancel"}:
        raise HTTPException(status_code=400, detail="Decision must be Approve, Reject, Return, or Cancel")
    if req.get("status") not in {"Submitted", "Under Review"}:
        raise HTTPException(status_code=409, detail=f"Requirement in status '{req['status']}' cannot be reviewed")

    reason = validate_meaningful_text(
        payload.reason,
        "Decision reason",
        required=payload.decision in {"Reject", "Return", "Cancel"},
        max_length=1000,
    )
    if payload.decision != "Cancel":
        await enforce_segregation_of_duties(current_user, req["requester_id"], payload.decision.lower(), "Requirement", req_id)

    now = utc_now_iso()
    tl_entries: List[Dict[str, Any]] = []
    any_approved = False
    any_rejected_or_returned = False
    if payload.line_decisions is not None:
        raw_lines = req.get("lines") or []
        if not raw_lines:
            raise HTTPException(status_code=400, detail="Per-line decisions require line items on this requirement")
        if not payload.line_decisions:
            raise HTTPException(status_code=400, detail="line_decisions cannot be empty when provided")
        line_map = {l["id"]: l for l in raw_lines}
        decision_map: Dict[str, LineDecision] = {}
        for ld in payload.line_decisions:
            if ld.line_id not in line_map:
                raise HTTPException(status_code=400, detail=f"Unknown requirement line '{ld.line_id}'")
            if ld.line_id in decision_map:
                raise HTTPException(status_code=400, detail=f"Duplicate decision for line '{ld.line_id}'")
            if ld.decision not in {"Approve", "Reject", "Return"}:
                raise HTTPException(status_code=400, detail=f"Line '{ld.line_id}': decision must be Approve, Reject, or Return")
            decision_map[ld.line_id] = ld
        missing = [lid for lid in line_map if lid not in decision_map]
        if missing:
            raise HTTPException(status_code=400, detail=f"Missing review decisions for line(s): {', '.join(missing)}")

        await enforce_segregation_of_duties(current_user, req["requester_id"], "review", "Requirement", req_id)
        updated_lines = []
        summary_parts = []
        for line_row in raw_lines:
            l_copy = dict(line_row)
            ld = decision_map[l_copy["id"]]
            uom_code = l_copy.get("unit_of_measurement", "Nos")
            req_qty = dec(l_copy.get("quantity", 0))
            if ld.decision == "Approve":
                app_qty = req_qty if ld.approved_qty is None else parse_quantity(ld.approved_qty, uom_code, field_label=f"Line {l_copy['id']} approved quantity")
                if app_qty > req_qty:
                    raise HTTPException(status_code=400, detail=f"Line {l_copy['id']}: approved quantity ({dec_num(app_qty, 3)}) cannot exceed requested quantity ({dec_num(req_qty, 3)})")
                ld_reason = validate_meaningful_text(ld.reason, f"Line {l_copy['id']} reduction reason", required=(app_qty < req_qty), max_length=500)
                app_num = dec_num(app_qty, 3)
                l_copy["status"] = _line_routing_after_approval(l_copy)
                l_copy["approved_qty"] = app_num
                l_copy["outstanding_qty"] = app_num
                l_copy["review_reason"] = ld_reason
                any_approved = True
                if app_qty < req_qty:
                    summary_parts.append(f"{l_copy['id']}: Approved reduced {app_num}/{dec_num(req_qty, 3)} {uom_code}")
                else:
                    summary_parts.append(f"{l_copy['id']}: Approved {app_num} {uom_code}")
            elif ld.decision == "Reject":
                ld_reason = validate_meaningful_text(ld.reason, f"Line {l_copy['id']} rejection reason", required=True, max_length=500)
                l_copy["status"] = "Rejected"
                l_copy["approved_qty"] = 0.0
                l_copy["outstanding_qty"] = 0.0
                l_copy["review_reason"] = ld_reason
                any_rejected_or_returned = True
                summary_parts.append(f"{l_copy['id']}: Rejected ({ld_reason})")
            else:
                ld_reason = validate_meaningful_text(ld.reason, f"Line {l_copy['id']} return reason", required=True, max_length=500)
                l_copy["status"] = "Returned for Modification"
                l_copy["approved_qty"] = 0.0
                l_copy["outstanding_qty"] = 0.0
                l_copy["review_reason"] = ld_reason
                any_rejected_or_returned = True
                summary_parts.append(f"{l_copy['id']}: Returned ({ld_reason})")
            updated_lines.append(l_copy)

        totals = _line_header_totals(updated_lines)
        if all(l["status"] == "Rejected" for l in updated_lines):
            new_status = "Rejected"
        elif any(l["status"] == "Returned for Modification" for l in updated_lines):
            new_status = "Returned for Modification"
        else:
            active_lines = [l for l in updated_lines if l["status"] not in {"Rejected", "Cancelled"}]
            new_status = _header_status_from_lines(active_lines, "Approved") if active_lines else "Rejected"
        tl_entries.append({
            "status": new_status,
            "actor": current_user["full_name"],
            "timestamp": now,
            "note": f"Per-line HOD review: {'; '.join(summary_parts)}" + (f" | Note: {reason}" if reason else ""),
        })
    elif payload.decision == "Approve":
        any_approved = True
        raw_lines = req.get("lines") or []
        updated_lines = []
        for line_row in raw_lines:
            l_copy = dict(line_row)
            route_status = _line_routing_after_approval(l_copy)
            l_copy["status"] = route_status
            l_copy["approved_qty"] = l_copy.get("quantity", 0)
            l_copy["outstanding_qty"] = l_copy.get("quantity", 0)
            updated_lines.append(l_copy)

        if updated_lines:
            new_status = _header_status_from_lines(updated_lines, "Approved")
            totals = _line_header_totals(updated_lines)
        else:
            new_status = _line_routing_after_approval(req)
            totals = {"approved_qty": req.get("quantity", 0), "outstanding_qty": req.get("quantity", 0)}

        tl_entries.append({
            "status": "Approved",
            "actor": current_user["full_name"],
            "timestamp": now,
            "note": f"HOD Approved{': ' + reason if reason else ''}",
        })
        tl_entries.append({
            "status": new_status,
            "actor": "System Workflow",
            "timestamp": now,
            "note": (
                "Routed to External / Service Pending (no stock action, no PR)."
                if new_status == "External / Service Pending"
                else ("Routed for classification review." if new_status == "Pending Classification" else "Routed for store availability review.")
            ),
        })
    else:
        any_rejected_or_returned = True
        status_map = {"Reject": "Rejected", "Return": "Returned for Modification", "Cancel": "Cancelled"}
        new_status = status_map[payload.decision]
        updated_lines = [{**line_row, "status": new_status, "approved_qty": 0.0, "outstanding_qty": 0.0} for line_row in (req.get("lines") or [])]
        totals = {"approved_qty": 0.0, "outstanding_qty": 0.0}
        tl_entries.append({"status": new_status, "actor": current_user["full_name"], "timestamp": now, "note": reason})

    await db["requirements"].update_one(
        {"id": req_id},
        {
            "$set": {
                **totals,
                "status": new_status,
                "approved_by": current_user["full_name"] if any_approved else req.get("approved_by"),
                "approved_at": now if any_approved else req.get("approved_at"),
                "review_reason": reason,
                "revision": int(req.get("revision", 1)) + 1,
                "updated_at": now,
                **({"lines": updated_lines} if updated_lines else {}),
            },
            "$push": {"timeline": {"$each": tl_entries}},
        },
    )
    await log_audit(
        current_user, f"REQUIREMENT_{payload.decision.upper()}", "Requirements", "Requirement", req_id,
        previous_value=req["status"], new_value=new_status, reason=reason,
    )
    if any_approved:
        has_stock_lines = any(l.get("status") == "Stock Check" for l in (updated_lines or [{"status": new_status}]))
        if has_stock_lines:
            await create_notification(
                title=f"Stock Check Required: {req_id}",
                message=f"Requirement {req_id} approved for store availability review.",
                category="Inventory",
                severity="info",
                target_roles=["Store Manager"],
                entity_type="Requirement",
                entity_id=req_id,
                action_url="/requirements",
            )
    if any_rejected_or_returned or not any_approved:
        await create_notification(
            title=f"Requirement {new_status}: {req_id}",
            message=f"Your requirement {req_id} was marked '{new_status}'. Reason: {reason}",
            category="Requirements",
            severity="warning" if new_status == "Rejected" else "info",
            target_user_ids=[req["requester_id"]],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
    updated = await db["requirements"].find_one({"id": req_id})
    return _safe_requirement_response(updated, current_user)


@router.post("/{req_id}/cancel")
@transactional
async def cancel_requirement(
    req_id: str,
    payload: RequirementCancel,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Cancel an unissued requirement and atomically release any active reservations."""
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    _check_expected_revision(req, payload.expected_revision)

    roles = set(get_effective_roles(current_user))
    is_owner = req.get("requester_id") == current_user.get("id")
    is_admin = bool(roles.intersection({"System Administrator", "Management/Admin", "Principal"}))
    is_dept_hod = "Department Head (HOD)" in roles and req.get("department_id") in get_user_assigned_departments(current_user)
    if not (is_owner or is_admin or is_dept_hod):
        raise HTTPException(status_code=403, detail="You are not authorized to cancel this requirement")

    if req.get("status") in {"Cancelled", "Rejected", "Closed"}:
        raise HTTPException(status_code=409, detail=f"Requirement is already '{req['status']}'")
    if dec(req.get("issued_qty", 0)) > 0:
        raise HTTPException(
            status_code=409,
            detail="Cannot cancel a requirement that already has posted stock issues. Use Short-Close Remainder for unissued balance.",
        )
    reason = validate_meaningful_text(payload.reason, "Cancellation reason", required=True, max_length=1000)
    now = utc_now_iso()

    # Release any active reservations atomically
    lines = req.get("lines") or []
    updated_lines = []
    for line in lines:
        res_qty = dec(line.get("reserved_qty", 0))
        if res_qty > 0 and line.get("item_id"):
            store_id = line.get("reserved_store_id") or req.get("reserved_store_id") or req.get("preferred_store_id") or "STR-CENTRAL"
            await post_stock_ledger(
                item_id=line["item_id"],
                store_id=store_id,
                txn_type="RELEASE_RESERVE",
                qty_delta=-res_qty,
                actor=current_user,
                reference_type="Requirement",
                reference_id=req_id,
                remarks=f"Released on cancellation: {reason}",
                skip_store_role_check=True,
            )
        updated_lines.append({**line, "reserved_qty": 0.0, "outstanding_qty": 0.0, "status": "Cancelled"})

    if not lines and dec(req.get("reserved_qty", 0)) > 0 and req.get("item_id"):
        res_qty = dec(req.get("reserved_qty", 0))
        store_id = req.get("reserved_store_id") or req.get("preferred_store_id") or "STR-CENTRAL"
        await post_stock_ledger(
            item_id=req["item_id"],
            store_id=store_id,
            txn_type="RELEASE_RESERVE",
            qty_delta=-res_qty,
            actor=current_user,
            reference_type="Requirement",
            reference_id=req_id,
            remarks=f"Released on cancellation: {reason}",
            skip_store_role_check=True,
        )

    await db["requirements"].update_one(
        {"id": req_id},
        {
            "$set": {
                "status": "Cancelled",
                "reserved_qty": 0.0,
                "outstanding_qty": 0.0,
                "cancel_reason": reason,
                "revision": int(req.get("revision", 1)) + 1,
                "updated_at": now,
                **({"lines": updated_lines} if updated_lines else {}),
            },
            "$push": {"timeline": {"status": "Cancelled", "actor": current_user["full_name"], "timestamp": now, "note": reason}},
        },
    )
    await log_audit(current_user, "REQUIREMENT_CANCELLED", "Requirements", "Requirement", req_id, previous_value=req["status"], new_value="Cancelled", reason=reason)
    updated = await db["requirements"].find_one({"id": req_id})
    return _safe_requirement_response(updated, current_user)


@router.post("/{req_id}/short-close")
@transactional
async def short_close_remainder(
    req_id: str,
    payload: ShortCloseRequest,
    current_user: Dict[str, Any] = Depends(require_roles(["Department Head (HOD)", "Principal", "Management/Admin", "System Administrator"])),
):
    """Short-close unissued approved demand (O only). Never closes unacknowledged posted issues."""
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    require_requirement_scope(current_user, req)
    _check_expected_revision(req, payload.expected_revision)

    reason = validate_meaningful_text(payload.reason, "Short-close reason", required=True, max_length=1000)
    line = _get_requirement_line(req, payload.line_id)
    outstanding = dec(line.get("outstanding_qty", 0))
    reserved = dec(line.get("reserved_qty", 0))
    unreserved_o = outstanding - reserved
    if unreserved_o <= 0:
        raise HTTPException(
            status_code=409,
            detail="No unreserved unissued demand remains to short-close. Release active reservations first.",
        )

    uom_code = line.get("unit_of_measurement", "Nos")
    close_qty = unreserved_o if payload.quantity is None else parse_quantity(payload.quantity, uom_code, field_label="Short-close quantity")
    if close_qty > unreserved_o:
        raise HTTPException(
            status_code=409,
            detail=f"Cannot short-close {dec_num(close_qty, 3)}; only {dec_num(unreserved_o, 3)} unreserved demand remains",
        )

    now = utc_now_iso()
    new_short_closed = dec(line.get("short_closed_qty", 0)) + close_qty
    new_outstanding = outstanding - close_qty
    if req.get("lines"):
        updated_fields = {
            "short_closed_qty": dec_num(new_short_closed, 3),
            "outstanding_qty": dec_num(new_outstanding, 3),
        }
        updated_fields["status"] = _derive_line_status({**line, **updated_fields})
        updated_lines = _replace_requirement_line(req, line["id"], updated_fields)
        totals = _line_header_totals(updated_lines)
        new_status = _header_status_from_lines(updated_lines, req["status"])
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {**totals, "lines": updated_lines, "status": new_status, "revision": int(req.get("revision", 1)) + 1, "updated_at": now},
                "$push": {"timeline": {"status": "Short-Closed Remainder", "actor": current_user["full_name"], "timestamp": now, "note": f"Short-closed {dec_num(close_qty, 3)} {uom_code} on {line['id']}: {reason}"}},
            },
        )
    else:
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {
                    "short_closed_qty": dec_num(new_short_closed, 3),
                    "outstanding_qty": dec_num(new_outstanding, 3),
                    "revision": int(req.get("revision", 1)) + 1,
                    "updated_at": now,
                },
                "$push": {"timeline": {"status": "Short-Closed Remainder", "actor": current_user["full_name"], "timestamp": now, "note": f"Short-closed {dec_num(close_qty, 3)} {uom_code}: {reason}"}},
            },
        )
        await _sync_requirement_receipt_state(db, req_id, now)

    await log_audit(
        current_user, "REQUIREMENT_SHORT_CLOSED", "Requirements", "Requirement", req_id,
        new_value={"line_id": line.get("id"), "short_closed_qty": dec_num(close_qty, 3)}, reason=reason,
    )
    updated = await db["requirements"].find_one({"id": req_id})
    return _safe_requirement_response(updated, current_user)


@router.get("/{req_id}/stock-availability")
async def preview_stock_availability(
    req_id: str,
    line_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    if not set(get_effective_roles(current_user)).intersection({"Store Manager", "System Administrator", "Management/Admin"}):
        raise HTTPException(status_code=403, detail="Store availability is restricted to authorized store roles")

    store_scope = await authorized_store_ids(db, current_user)
    if store_id:
        await require_store_access(db, current_user, store_id)
    elif store_scope is not None and not store_scope:
        raise HTTPException(status_code=403, detail="No store is assigned to this account")

    line = _get_requirement_line(req, line_id)
    if line.get("item_type") == "Service":
        raise HTTPException(status_code=400, detail="Service lines do not use physical store inventory")

    matched_item = await db["inventory_items"].find_one({"id": line["item_id"]}) if line.get("item_id") else None
    store_filter = {"id": {"$in": list(store_scope)}} if store_scope is not None else {}
    stores = await db["store_locations"].find(store_filter).to_list(50)
    store_lookup = {s["id"]: s["name"] for s in stores}
    store_breakdown = []
    total_available = Decimal("0")
    if matched_item:
        for sid, bal in (matched_item.get("store_balances") or {}).items():
            if store_scope is not None and sid not in store_scope:
                continue
            if store_id and sid != store_id:
                continue
            avail = compute_store_available(bal)
            total_available += avail
            store_breakdown.append({
                "store_id": sid,
                "store_name": store_lookup.get(sid, sid),
                "on_hand": dec_num(dec(bal.get("on_hand", 0)), 3),
                "reserved": dec_num(dec(bal.get("reserved", 0)), 3),
                "quarantine": dec_num(dec(bal.get("quarantine", 0)), 3),
                "available": dec_num(avail, 3),
            })

    needed = dec(line.get("outstanding_qty", line.get("quantity", 0)))
    line_reserved = dec(line.get("reserved_qty", 0))
    unreserved_needed = max(Decimal("0"), needed - line_reserved)
    if not matched_item:
        scenario = "Pending Classification — No linked catalogue item"
    elif total_available >= unreserved_needed and unreserved_needed > 0:
        scenario = "Full Availability — Internal Fulfilment Ready"
    elif total_available > 0:
        scenario = f"Partial Availability — Up to {dec_num(total_available, 3)} available; {dec_num(unreserved_needed - total_available, 3)} remains pending"
    else:
        scenario = f"No Stock Available — {dec_num(unreserved_needed, 3)} remains pending stock"

    return {
        "requirement_id": req_id,
        "line_id": line.get("id"),
        "matched_item_id": matched_item["id"] if matched_item else None,
        "matched_item_code": matched_item["item_code"] if matched_item else None,
        "matched_item_name": matched_item["name"] if matched_item else None,
        "item_version": int((matched_item or {}).get("version", 0)),
        "unit_of_measurement": line.get("unit_of_measurement", req.get("unit_of_measurement", "Nos")),
        "requested_qty": line.get("quantity", req["quantity"]),
        "reserved_qty": dec_num(line_reserved, 3),
        "outstanding_qty": dec_num(needed, 3),
        "unreserved_outstanding_qty": dec_num(unreserved_needed, 3),
        "total_available": dec_num(total_available, 3),
        "recommended_scenario": scenario,
        "store_breakdown": store_breakdown,
    }


@router.post("/{req_id}/stock-check")
@transactional
async def execute_stock_check(
    req_id: str,
    payload: StockCheckAction,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="stock_check",
        resource_id=req_id, idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached

    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    await require_store_access(db, current_user, payload.store_id)
    if payload.action not in {"issue", "reserve", "propose_substitute"}:
        raise HTTPException(status_code=400, detail="Action must be issue, reserve, or propose_substitute")

    line = _get_requirement_line(req, payload.line_id)
    if req["status"] not in (
        "Stock Check", "Approved", "Partially Fulfilled", "Partially Reserved", "Stock Reserved",
        "Pending Stock", "Pending Classification", "External / Service Pending",
        "Issued - Awaiting Acknowledgement",
    ):
        raise HTTPException(status_code=400, detail=f"Stock check not valid when status is '{req['status']}'")

    if line.get("item_type") == "Service":
        raise HTTPException(status_code=400, detail="Service lines cannot be processed through physical stock issue/reservation")

    if payload.action == "propose_substitute":
        if not payload.substitute_item_id:
            raise HTTPException(status_code=400, detail="Substitute item ID is required")
        sub_item = await db["inventory_items"].find_one({"id": payload.substitute_item_id, "is_active": {"$ne": False}})
        if not sub_item:
            raise HTTPException(status_code=404, detail="Substitute item not found")
        original_item = await db["inventory_items"].find_one({"id": line.get("item_id")}) if line.get("item_id") else None
        permitted_substitutes = set((original_item or {}).get("approved_substitute_item_ids") or [])
        if sub_item["id"] == line.get("item_id") or sub_item["id"] not in permitted_substitutes:
            raise HTTPException(status_code=400, detail="This item is not an approved substitute for the selected line")
        if sub_item.get("unit_of_measurement") != line.get("unit_of_measurement"):
            raise HTTPException(status_code=400, detail="Substitute unit must match the requirement line")
        sub_balance = (sub_item.get("store_balances") or {}).get(payload.store_id) or {}
        sub_available = compute_store_available(sub_balance)
        if sub_available <= 0:
            raise HTTPException(status_code=409, detail="The approved substitute has no available stock in the selected store")
        proposal = {
            "line_id": line.get("id"),
            "substitute_item_id": sub_item["id"],
            "substitute_item_code": sub_item["item_code"],
            "substitute_item_name": sub_item["name"],
            "available_qty": dec_num(sub_available, 3),
            "store_id": payload.store_id,
            "proposed_by": current_user["full_name"],
            "proposed_at": utc_now_iso(),
            "remarks": payload.remarks or "",
            "status": "Pending Requester Acceptance",
        }
        tl = {
            "status": "Substitute Proposed",
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
            "note": f"Proposed substitute {sub_item['name']} ({sub_item['item_code']})",
        }
        await db["requirements"].update_one(
            {"id": req_id},
            {"$set": {"substitute_proposal": proposal, "updated_at": utc_now_iso()}, "$push": {"timeline": tl}},
        )
        await create_notification(
            title=f"Substitute Item Proposed: {req_id}",
            message=f"Store proposed '{sub_item['name']}' for requirement {req_id}. Please accept or decline.",
            category="Requirements",
            severity="info",
            target_user_ids=[req["requester_id"]],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
        updated = await db["requirements"].find_one({"id": req_id})
        resp = _safe_requirement_response(updated, current_user)
        await save_idempotency(db, actor_id=current_user["id"], action="stock_check", resource_id=req_id, idempotency_key=idem_key, payload=payload.model_dump(), response=resp)
        return resp

    # Strictly look up linked item_id only — NO regex fallback for custom lines!
    item = await db["inventory_items"].find_one({"id": line.get("item_id")}) if line.get("item_id") else None
    if not item:
        pending_state = "Pending Classification"
        changed_lines = _replace_requirement_line(req, line["id"], {"status": pending_state}) if req.get("lines") else []
        header_state = _header_status_from_lines(changed_lines, req["status"]) if changed_lines else pending_state
        updates: Dict[str, Any] = {"status": header_state, "updated_at": utc_now_iso()}
        if req.get("lines"):
            updates["lines"] = changed_lines
            updates.update(_line_header_totals(changed_lines))
        tl = {
            "status": pending_state,
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
            "note": f"Line {line.get('id', req_id)} has no linked catalogue item and requires authorized classification.",
        }
        await db["requirements"].update_one({"id": req_id}, {"$set": updates, "$push": {"timeline": tl}})
        updated = await db["requirements"].find_one({"id": req_id})
        return _safe_requirement_response(updated, current_user)

    needed = dec(line.get("outstanding_qty", line.get("quantity", 0)))
    line_reserved = dec(line.get("reserved_qty", 0))
    unreserved_needed = max(Decimal("0"), needed - line_reserved)
    if unreserved_needed <= 0:
        raise HTTPException(
            status_code=409,
            detail="No unreserved demand remains on this line. Use Handover Reserved or Release Reservation.",
        )

    bal = (item.get("store_balances") or {}).get(payload.store_id)
    avail_in_store = compute_store_available(bal)

    if avail_in_store <= 0:
        pending_state = "Pending Stock"
        changed_lines = _replace_requirement_line(req, line["id"], {"status": pending_state}) if req.get("lines") else []
        header_state = _header_status_from_lines(changed_lines, req["status"]) if changed_lines else pending_state
        updates = {"status": header_state, "updated_at": utc_now_iso()}
        if req.get("lines"):
            updates["lines"] = changed_lines
            updates.update(_line_header_totals(changed_lines))
        tl = {
            "status": pending_state,
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
            "note": f"No usable stock in {payload.store_id}; unissued demand {dec_num(unreserved_needed, 3)} remains pending.",
        }
        await db["requirements"].update_one({"id": req_id}, {"$set": updates, "$push": {"timeline": tl}})
        await create_notification(
            title=f"Stock pending: {req_id}",
            message=f"{line['item_name']} remains pending stock.",
            category="Inventory",
            target_user_ids=[req["requester_id"]],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
        updated = await db["requirements"].find_one({"id": req_id})
        return _safe_requirement_response(updated, current_user)

    # Explicit confirmed quantity — NO silent min() capping!
    if payload.issue_qty is None or (isinstance(payload.issue_qty, str) and not payload.issue_qty.strip()):
        raise HTTPException(
            status_code=400,
            detail=f"Explicit confirmed quantity is required (max permitted for this line and store: {dec_num(min(unreserved_needed, avail_in_store), 3)})",
        )
    uom_code = line.get("unit_of_measurement", item.get("unit_of_measurement", "Nos"))
    qty_to_process = parse_quantity(payload.issue_qty, uom_code, field_label="Transaction quantity")
    if qty_to_process > unreserved_needed:
        raise HTTPException(
            status_code=409,
            detail=f"Requested quantity ({dec_num(qty_to_process, 3)}) exceeds unreserved line demand ({dec_num(unreserved_needed, 3)})",
        )
    if qty_to_process > avail_in_store:
        raise HTTPException(
            status_code=409,
            detail=f"Requested quantity ({dec_num(qty_to_process, 3)}) exceeds available stock in {payload.store_id} ({dec_num(avail_in_store, 3)})",
        )

    if payload.action == "reserve":
        await post_stock_ledger(
            item_id=item["id"],
            store_id=payload.store_id,
            txn_type="RESERVE",
            qty_delta=qty_to_process,
            actor=current_user,
            reference_type="Requirement",
            reference_id=req_id,
            remarks=f"Stock reserved for {req_id} ({line.get('id', '')}): {payload.remarks or ''}",
        )
        reserved_total = line_reserved + qty_to_process
        now = utc_now_iso()
        if req.get("lines"):
            line_updates = _replace_requirement_line(req, line["id"], {
                "reserved_qty": dec_num(reserved_total, 3),
                "status": "Stock Reserved" if reserved_total >= needed else "Partially Reserved",
                "reserved_store_id": payload.store_id,
            })
            new_status = _header_status_from_lines(line_updates, req["status"])
            await db["requirements"].update_one(
                {"id": req_id},
                {
                    "$set": {**_line_header_totals(line_updates), "lines": line_updates, "status": new_status, "updated_at": now},
                    "$push": {"timeline": {"status": new_status, "actor": current_user["full_name"], "timestamp": now, "note": f"Reserved {dec_num(qty_to_process, 3)} {uom_code} in {payload.store_id}. Unissued demand remains {dec_num(needed, 3)}."}},
                },
            )
        else:
            new_status = "Stock Reserved" if reserved_total >= needed else "Partially Reserved"
            await db["requirements"].update_one(
                {"id": req_id},
                {
                    "$set": {"item_id": item["id"], "reserved_qty": dec_num(reserved_total, 3), "reserved_store_id": payload.store_id, "status": new_status, "updated_at": now},
                    "$push": {"timeline": {"status": new_status, "actor": current_user["full_name"], "timestamp": now, "note": f"Reserved {dec_num(qty_to_process, 3)} {uom_code} in {payload.store_id}."}},
                },
            )
        await create_notification(
            title=f"Stock Ready for Collection: {req_id}",
            message=f"{dec_num(qty_to_process, 3)} {uom_code} of {item['name']} has been reserved for collection.",
            category="Inventory",
            severity="info",
            target_user_ids=[req["requester_id"]],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements?collection=ready",
        )
    else:
        await _post_internal_issue(
            db,
            req=req,
            line=line,
            item=item,
            store_id=payload.store_id,
            qty=qty_to_process,
            consume_reserved=Decimal("0"),
            actor=current_user,
            handover_condition=payload.handover_condition,
            expected_return_date=payload.expected_return_date,
            alternate_recipient_id=payload.alternate_recipient_id,
            alternate_recipient_auth_note=payload.alternate_recipient_auth_note,
            remarks=payload.remarks or "",
        )

    updated = await db["requirements"].find_one({"id": req_id})
    resp = _safe_requirement_response(updated, current_user)
    await save_idempotency(
        db, actor_id=current_user["id"], action="stock_check",
        resource_id=req_id, idempotency_key=idem_key, payload=payload.model_dump(), response=resp,
    )
    return resp


@router.post("/{req_id}/issue-reserved")
@transactional
async def issue_reserved_stock(
    req_id: str,
    line_id: Optional[str] = Query(None),
    payload: Optional[IssueReservedRequest] = None,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    body = payload or IssueReservedRequest(line_id=line_id)
    effective_line_id = body.line_id or line_id
    idem_key = x_idempotency_key or body.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="issue_reserved",
        resource_id=req_id, idempotency_key=idem_key,
        payload={**body.model_dump(), "line_id": effective_line_id},
    )
    if cached is not None:
        return cached

    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    line = _get_requirement_line(req, effective_line_id)
    res_qty = dec(line.get("reserved_qty", req.get("reserved_qty", 0)))
    if res_qty <= 0:
        raise HTTPException(status_code=400, detail="No reserved stock to issue")

    uom_code = line.get("unit_of_measurement", req.get("unit_of_measurement", "Nos"))
    handover_qty = res_qty if body.issue_qty is None else parse_quantity(body.issue_qty, uom_code, field_label="Handover quantity")
    if handover_qty > res_qty:
        raise HTTPException(
            status_code=409,
            detail=f"Handover quantity ({dec_num(handover_qty, 3)}) exceeds active reservation ({dec_num(res_qty, 3)})",
        )

    store_id = line.get("reserved_store_id") or req.get("reserved_store_id") or req.get("preferred_store_id") or "STR-CENTRAL"
    item_id = line.get("item_id") or req.get("item_id")
    item = await db["inventory_items"].find_one({"id": item_id})
    if not item:
        raise HTTPException(status_code=404, detail="Linked inventory item not found")

    await _post_internal_issue(
        db,
        req=req,
        line=line,
        item=item,
        store_id=store_id,
        qty=handover_qty,
        consume_reserved=handover_qty,
        actor=current_user,
        handover_condition=body.handover_condition,
        expected_return_date=body.expected_return_date,
        alternate_recipient_id=body.alternate_recipient_id,
        alternate_recipient_auth_note=body.alternate_recipient_auth_note,
        remarks=body.remarks or "Reserved stock handed over",
    )
    updated = await db["requirements"].find_one({"id": req_id})
    resp = _safe_requirement_response(updated, current_user)
    await save_idempotency(
        db, actor_id=current_user["id"], action="issue_reserved",
        resource_id=req_id, idempotency_key=idem_key,
        payload={**body.model_dump(), "line_id": effective_line_id}, response=resp,
    )
    return resp


@router.post("/{req_id}/release-reservation")
@transactional
async def release_reservation(
    req_id: str,
    payload: ReleaseReservationRequest,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="release_reservation",
        resource_id=req_id, idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached

    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    reason = validate_meaningful_text(payload.reason, "Release reason", required=True, max_length=1000)

    line = _get_requirement_line(req, payload.line_id)
    res_qty = dec(line.get("reserved_qty", req.get("reserved_qty", 0)))
    if res_qty <= 0:
        raise HTTPException(status_code=400, detail="No active reservation to release")
    uom_code = line.get("unit_of_measurement", "Nos")
    rel_qty = res_qty if payload.quantity is None else parse_quantity(payload.quantity, uom_code, field_label="Release quantity")
    if rel_qty > res_qty:
        raise HTTPException(status_code=409, detail=f"Cannot release {dec_num(rel_qty, 3)}; only {dec_num(res_qty, 3)} reserved")

    store_id = line.get("reserved_store_id") or req.get("reserved_store_id") or req.get("preferred_store_id") or "STR-CENTRAL"
    item_id = line.get("item_id") or req.get("item_id")
    await post_stock_ledger(
        item_id=item_id,
        store_id=store_id,
        txn_type="RELEASE_RESERVE",
        qty_delta=-rel_qty,
        actor=current_user,
        reference_type="Requirement",
        reference_id=req_id,
        remarks=f"Released reservation ({line.get('id', req_id)}): {reason}",
    )

    new_reserved = res_qty - rel_qty
    now = utc_now_iso()
    if req.get("lines"):
        updated_fields = {"reserved_qty": dec_num(new_reserved, 3)}
        if new_reserved == 0 and dec(line.get("issued_qty", 0)) == 0:
            updated_fields["status"] = "Stock Check"
        else:
            updated_fields["status"] = _derive_line_status({**line, **updated_fields})
        updated_lines = _replace_requirement_line(req, line["id"], updated_fields)
        totals = _line_header_totals(updated_lines)
        new_status = _header_status_from_lines(updated_lines, req["status"])
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {**totals, "lines": updated_lines, "status": new_status, "updated_at": now},
                "$push": {"timeline": {"status": "Reservation Released", "actor": current_user["full_name"], "timestamp": now, "note": f"Released {dec_num(rel_qty, 3)} {uom_code}: {reason}"}},
            },
        )
    else:
        new_status = "Stock Check" if (new_reserved == 0 and dec(req.get("issued_qty", 0)) == 0) else req["status"]
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {"reserved_qty": dec_num(new_reserved, 3), "status": new_status, "updated_at": now},
                "$push": {"timeline": {"status": "Reservation Released", "actor": current_user["full_name"], "timestamp": now, "note": f"Released {dec_num(rel_qty, 3)} {uom_code}: {reason}"}},
            },
        )

    await log_audit(current_user, "RESERVATION_RELEASED", "Requirements", "Requirement", req_id, new_value={"released_qty": dec_num(rel_qty, 3), "line_id": line.get("id")}, reason=reason)
    updated = await db["requirements"].find_one({"id": req_id})
    resp = _safe_requirement_response(updated, current_user)
    await save_idempotency(db, actor_id=current_user["id"], action="release_reservation", resource_id=req_id, idempotency_key=idem_key, payload=payload.model_dump(), response=resp)
    return resp


@router.put("/{req_id}/substitute-decision")
@transactional
async def decide_substitute(
    req_id: str,
    payload: SubstituteDecision,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req or not req.get("substitute_proposal"):
        raise HTTPException(status_code=404, detail="Substitute proposal not found")
    await _require_requirement_access(db, current_user, req)
    if req.get("requester_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="Only the requester may accept or decline a substitute")
    prop = dict(req["substitute_proposal"])
    prop["status"] = "Accepted" if payload.accepted else "Declined"
    prop["decision_by"] = current_user["full_name"]
    prop["decision_at"] = utc_now_iso()
    prop["decision_remarks"] = payload.remarks

    updates: Dict[str, Any] = {"substitute_proposal": prop, "updated_at": utc_now_iso()}
    if payload.accepted:
        line_id = prop.get("line_id")
        if line_id and req.get("lines"):
            source_line = next((row for row in req["lines"] if row.get("id") == line_id), None)
            if not source_line:
                raise HTTPException(status_code=409, detail="The proposed requirement line no longer exists")
            item = await db["inventory_items"].find_one({"id": prop["substitute_item_id"], "is_active": {"$ne": False}})
            if not item or item.get("unit_of_measurement") != source_line.get("unit_of_measurement"):
                raise HTTPException(status_code=409, detail="The proposed substitute is no longer an active compatible catalogue item")
            updates["lines"] = _replace_requirement_line(req, line_id, {
                "item_id": item["id"], "item_name": item["name"],
                "category": item.get("category"), "item_type": item.get("item_type"),
                "classification_status": "Confirmed",
            })
            if req["lines"][0].get("id") == line_id:
                updates.update({"item_id": item["id"], "item_name": item["name"], "category": item.get("category"), "item_type": item.get("item_type")})
        else:
            updates["item_id"] = prop["substitute_item_id"]
            updates["item_name"] = prop["substitute_item_name"]

    tl = {
        "status": f"Substitute {'Accepted' if payload.accepted else 'Declined'}",
        "actor": current_user["full_name"],
        "timestamp": utc_now_iso(),
        "note": f"{prop['substitute_item_name']} — {payload.remarks}",
    }
    await db["requirements"].update_one({"id": req_id}, {"$set": updates, "$push": {"timeline": tl}})
    updated = await db["requirements"].find_one({"id": req_id})
    return _safe_requirement_response(updated, current_user)


@router.put("/{req_id}/close")
@transactional
async def close_requirement(req_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)
    if not set(get_effective_roles(current_user)).intersection({"System Administrator", "Management/Admin", "Principal"}):
        raise HTTPException(status_code=403, detail="Only an authorized closure role may close a requirement")

    issues = await db["stock_issues"].find({"reference_type": "Requirement", "reference_id": req_id}).to_list(500)
    if any(issue.get("receipt_status") != "Acknowledged" for issue in issues):
        raise HTTPException(status_code=409, detail="All issued quantities must be independently acknowledged before closure")
    if any(dec(issue.get("pending_ack_qty", 0)) > 0 or dec(issue.get("disputed_qty", 0)) > 0 for issue in issues):
        raise HTTPException(status_code=409, detail="Open pending or disputed receipt quantities block closure")

    open_disputes = await db["receipt_discrepancies"].count_documents({"requirement_id": req_id, "status": "Open"})
    if open_disputes > 0:
        raise HTTPException(status_code=409, detail="Unresolved receipt discrepancy cases block closure")

    # Enforce O=P=D=Q=0 invariant
    if dec(req.get("outstanding_qty", 0)) > 0 or dec(req.get("reserved_qty", 0)) > 0:
        raise HTTPException(status_code=409, detail="Cannot close while outstanding unissued or reserved quantities remain")
    if dec(req.get("pending_ack_qty", 0)) > 0 or dec(req.get("disputed_qty", 0)) > 0:
        raise HTTPException(status_code=409, detail="Cannot close while pending acknowledgement or disputed quantities remain")
    if req["status"] != "Fulfilled":
        raise HTTPException(status_code=409, detail=f"Only fulfilled requirements can be closed (current: {req['status']})")

    now = utc_now_iso()
    tl = {"status": "Closed", "actor": current_user["full_name"], "timestamp": now, "note": "Requirement closed (O=P=D=Q=0 verified)"}
    await db["requirements"].update_one({"id": req_id}, {"$set": {"status": "Closed", "closed_at": now, "updated_at": now}, "$push": {"timeline": tl}})
    await log_audit(current_user, "REQUIREMENT_CLOSED", "Requirements", "Requirement", req_id, previous_value="Fulfilled", new_value="Closed")
    updated = await db["requirements"].find_one({"id": req_id})
    return _safe_requirement_response(updated, current_user)


@router.post("/issues/{issue_id}/receipt")
@transactional
async def acknowledge_internal_receipt(
    issue_id: str,
    payload: ReceiptReport,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """§5.10 Recipient-side receipt event. Deliberately does NOT touch stock."""
    db = get_db()
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="acknowledge_receipt",
        resource_id=issue_id, idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached

    issue = await db["stock_issues"].find_one({"id": issue_id, "reference_type": "Requirement"})
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    req = await db["requirements"].find_one({"id": issue.get("reference_id")})
    if not req:
        raise HTTPException(status_code=404, detail="Issue not found")

    if issue.get("issued_by_id") == current_user.get("id"):
        raise HTTPException(status_code=403, detail="The issuer cannot acknowledge receipt on behalf of the recipient")

    expected_recipient = issue.get("alternate_recipient_id") or issue.get("issued_to_id") or req.get("requester_id")
    if current_user.get("id") != expected_recipient:
        raise HTTPException(status_code=403, detail="Only the designated recipient may report receipt")

    if issue.get("receipt_status") == "Acknowledged":
        raise HTTPException(status_code=409, detail="This issue has already been fully acknowledged")
    if issue.get("receipt_status") == "Discrepancy - Under Review":
        raise HTTPException(status_code=409, detail="An open discrepancy is already under review for this issue")

    eff_issued = dec(issue.get("effective_issued_qty", issue.get("quantity", 0)))
    prev_ack = dec(issue.get("acknowledged_qty", 0))
    pending_before = eff_issued - prev_ack
    if pending_before <= 0:
        raise HTTPException(status_code=409, detail="No pending receipt quantity remains for this issue")

    uom_code = issue.get("unit_of_measurement", req.get("unit_of_measurement", "Nos"))
    received = parse_quantity(payload.received_qty, uom_code, allow_zero=True, field_label="Received quantity")
    if received > pending_before:
        raise HTTPException(
            status_code=400,
            detail=f"Received quantity ({dec_num(received, 3)}) exceeds remaining unconfirmed issued quantity ({dec_num(pending_before, 3)})",
        )
    if payload.condition not in {"Good", "Damaged", "Wrong Item"}:
        raise HTTPException(status_code=400, detail="Condition must be Good, Damaged, or Wrong Item")

    if payload.accepted_qty is not None and not (isinstance(payload.accepted_qty, str) and not payload.accepted_qty.strip()):
        accepted = parse_quantity(payload.accepted_qty, uom_code, allow_zero=True, field_label="Accepted quantity")
    else:
        accepted = received if (payload.condition == "Good" and not payload.discrepancy_type) else Decimal("0")

    if accepted > received:
        raise HTTPException(status_code=400, detail="Accepted quantity cannot exceed physically received quantity")

    if received == Decimal("0") and not (payload.discrepancy_type or "").strip():
        raise HTTPException(status_code=400, detail="Explicit 0 receipt requires a discrepancy type (e.g., Not received) and explanation")

    disputed_delta = pending_before - accepted
    if disputed_delta > Decimal("0") or payload.condition != "Good" or (payload.discrepancy_type or "").strip():
        disc_type = validate_meaningful_text(payload.discrepancy_type, "Discrepancy type", required=True, max_length=100)
        remarks = validate_meaningful_text(payload.remarks, "Discrepancy explanation", required=True, max_length=1000)
        receipt_status = "Discrepancy - Under Review"
    else:
        disc_type = None
        remarks = validate_meaningful_text(payload.remarks, "Remarks", required=False, max_length=1000)
        receipt_status = "Acknowledged"

    now = utc_now_iso()
    receipt_id = await next_sequence_code("RCP", include_year=True, pad=5)
    new_ack = prev_ack + accepted
    new_disputed = disputed_delta if receipt_status != "Acknowledged" else Decimal("0")
    new_pending = Decimal("0")

    event = {
        "id": receipt_id,
        "issue_id": issue_id,
        "requirement_id": req["id"],
        "requirement_line_id": issue.get("requirement_line_id"),
        "recipient_id": current_user["id"],
        "recipient_name": current_user["full_name"],
        "original_requester_id": req.get("requester_id"),
        "issued_qty": dec_num(eff_issued, 3),
        "received_qty": dec_num(received, 3),
        "accepted_qty": dec_num(accepted, 3),
        "disputed_qty": dec_num(new_disputed, 3),
        "unit_of_measurement": uom_code,
        "condition": payload.condition,
        "discrepancy_type": disc_type,
        "remarks": remarks,
        "status": receipt_status,
        "created_at": now,
    }
    await db["receipt_acknowledgements"].insert_one(event)

    issue_updates = {
        "receipt_status": receipt_status,
        "acknowledged_qty": dec_num(new_ack, 3),
        "pending_ack_qty": dec_num(new_pending, 3),
        "disputed_qty": dec_num(new_disputed, 3),
        "receipt_ref": receipt_id,
        "last_receipt_at": now,
    }
    discrepancy_id = None
    if receipt_status != "Acknowledged":
        discrepancy_id = await next_sequence_code("DSC", include_year=True, pad=5)
        await db["receipt_discrepancies"].insert_one({
            "id": discrepancy_id,
            "issue_id": issue_id,
            "receipt_id": receipt_id,
            "requirement_id": req["id"],
            "requirement_line_id": issue.get("requirement_line_id"),
            "store_id": issue.get("store_id"),
            "item_id": issue.get("item_id"),
            "item_name": issue.get("item_name"),
            "unit_of_measurement": uom_code,
            "expected_qty": dec_num(pending_before, 3),
            "reported_received_qty": dec_num(received, 3),
            "accepted_qty": dec_num(accepted, 3),
            "disputed_qty": dec_num(new_disputed, 3),
            "discrepancy_type": disc_type,
            "condition": payload.condition,
            "reason": remarks,
            "reported_by_id": current_user["id"],
            "reported_by_name": current_user["full_name"],
            "status": "Open",
            "created_at": now,
        })
        issue_updates["open_discrepancy_id"] = discrepancy_id

    await db["stock_issues"].update_one({"id": issue_id}, {"$set": issue_updates, "$inc": {"version": 1}})
    await _sync_requirement_receipt_state(db, req["id"], now)
    tl_note = (
        f"Receipt confirmed ({receipt_id}) for {issue_id}"
        f"{' [' + str(issue.get('requirement_line_id')) + ']' if issue.get('requirement_line_id') else ''}: "
        f"accepted {dec_num(accepted, 3)} {uom_code} (received {dec_num(received, 3)} {uom_code})."
        if receipt_status == "Acknowledged"
        else f"Receipt discrepancy reported ({receipt_id}"
             f"{' / ' + discrepancy_id if discrepancy_id else ''}) for {issue_id}"
             f"{' [' + str(issue.get('requirement_line_id')) + ']' if issue.get('requirement_line_id') else ''}: "
             f"{disc_type}, accepted {dec_num(accepted, 3)}/{dec_num(pending_before, 3)} {uom_code}, "
             f"disputed {dec_num(new_disputed, 3)} {uom_code}. Reason: {remarks}"
    )
    await db["requirements"].update_one(
        {"id": req["id"]},
        {"$push": {"timeline": {
            "status": receipt_status,
            "actor": current_user["full_name"],
            "timestamp": now,
            "issue_id": issue_id,
            "line_id": issue.get("requirement_line_id"),
            "receipt_id": receipt_id,
            "discrepancy_id": discrepancy_id,
            "qty": dec_num(accepted, 3),
            "uom": uom_code,
            "reason": remarks,
            "note": tl_note,
        }}},
    )

    await log_audit(
        current_user, "INTERNAL_RECEIPT_REPORTED", "Requirements", "StockIssue", issue_id,
        new_value=event, reason=remarks,
    )
    if receipt_status != "Acknowledged":
        await create_notification(
            title=f"Receipt discrepancy reported: {req['id']}",
            message=f"Discrepancy ({disc_type}, qty {dec_num(new_disputed, 3)} {uom_code}) reported for issue {issue_id}. Store review required.",
            category="Receipt",
            severity="warning",
            target_roles=["Store Manager", "Management/Admin"],
            entity_type="StockIssue",
            entity_id=issue_id,
            action_url=f"/requirements?receipt=disputed&issue_id={issue_id}",
        )
    elif issue.get("alternate_recipient_id") and req.get("requester_id") != current_user.get("id"):
        await create_notification(
            title=f"Alternate receipt confirmed: {req['id']}",
            message=f"{current_user['full_name']} confirmed receipt of {dec_num(accepted, 3)} {uom_code} ({issue_id}).",
            category="Receipt",
            severity="info",
            target_user_ids=[req["requester_id"]],
            entity_type="StockIssue",
            entity_id=issue_id,
            action_url=f"/requirements?issue_id={issue_id}",
        )

    resp = {
        "receipt_id": receipt_id,
        "discrepancy_id": discrepancy_id,
        "status": receipt_status,
        "acknowledged_qty": dec_num(new_ack, 3),
        "disputed_qty": dec_num(new_disputed, 3),
        "pending_ack_qty": dec_num(new_pending, 3),
        "stock_changed": False,
    }
    await save_idempotency(
        db, actor_id=current_user["id"], action="acknowledge_receipt",
        resource_id=issue_id, idempotency_key=idem_key, payload=payload.model_dump(), response=resp,
    )
    return resp


@router.put("/issues/{issue_id}/discrepancy")
@transactional
async def review_receipt_discrepancy(
    issue_id: str,
    payload: DiscrepancyReview,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "Management/Admin", "Principal", "System Administrator"])),
):
    """Investigate and resolve a receipt discrepancy per §5.10D."""
    allowed_actions = {
        "request_reconfirmation",
        "resolve_found_delivered",
        "resolve_corrective_reversal",
        "keep_open",
    }
    if payload.action not in allowed_actions:
        raise HTTPException(status_code=400, detail=f"Action must be one of: {', '.join(sorted(allowed_actions))}")
    remarks = validate_meaningful_text(payload.remarks, "Review remarks", required=True, max_length=1000)

    db = get_db()
    issue = await db["stock_issues"].find_one({"id": issue_id, "receipt_status": "Discrepancy - Under Review"})
    if not issue:
        raise HTTPException(status_code=404, detail="Open receipt discrepancy not found")
    req = await db["requirements"].find_one({"id": issue.get("reference_id")})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    await _require_requirement_access(db, current_user, req)

    roles = set(get_effective_roles(current_user))
    is_resolver = bool(roles.intersection({"Management/Admin", "Principal", "System Administrator"}))
    if payload.action in {"resolve_found_delivered", "resolve_corrective_reversal"} and not is_resolver:
        raise HTTPException(
            status_code=403,
            detail="Only an independently authorized resolver (Management/Admin, Principal, System Administrator) may resolve or reverse stock for a discrepancy",
        )
    if payload.action == "request_reconfirmation" and "Store Manager" in roles and not is_resolver:
        await require_store_access(db, current_user, issue.get("store_id", ""))

    now = utc_now_iso()
    uom_code = issue.get("unit_of_measurement", "Nos")
    disputed_qty = dec(issue.get("disputed_qty", 0))
    eff_issued = dec(issue.get("effective_issued_qty", issue.get("quantity", 0)))
    ack_qty = dec(issue.get("acknowledged_qty", 0))
    stock_changed = False
    reversal_txn_id = None

    if payload.action == "request_reconfirmation":
        new_receipt_status = "Awaiting Acknowledgement"
        new_pending = disputed_qty
        new_disputed = Decimal("0")
        new_eff = eff_issued
        disc_status = "Open"
    elif payload.action == "keep_open":
        new_receipt_status = "Discrepancy - Under Review"
        new_pending = dec(issue.get("pending_ack_qty", 0))
        new_disputed = disputed_qty
        new_eff = eff_issued
        disc_status = "Open"
    elif payload.action == "resolve_found_delivered":
        # Missing goods physically confirmed later without moving stock again
        new_receipt_status = "Awaiting Acknowledgement"
        new_pending = disputed_qty
        new_disputed = Decimal("0")
        new_eff = eff_issued
        disc_status = "Pending Recipient Reconfirmation"
    else:  # resolve_corrective_reversal
        rev_qty = disputed_qty if payload.quantity is None else parse_quantity(payload.quantity, uom_code, field_label="Reversal quantity")
        if rev_qty > disputed_qty:
            raise HTTPException(status_code=409, detail=f"Reversal quantity ({dec_num(rev_qty, 3)}) cannot exceed disputed quantity ({dec_num(disputed_qty, 3)})")
        txn = await post_stock_ledger(
            item_id=issue["item_id"],
            store_id=issue["store_id"],
            txn_type="ISSUE_REVERSAL",
            qty_delta=rev_qty,
            actor=current_user,
            reference_type="ReceiptDiscrepancy",
            reference_id=issue.get("open_discrepancy_id") or issue_id,
            remarks=f"Authorized corrective reversal for {issue_id}: {remarks}",
            extra={"issue_id": issue_id, "evidence_ref": payload.evidence_ref or ""},
        )
        stock_changed = True
        reversal_txn_id = txn["id"]
        new_eff = eff_issued - rev_qty
        new_disputed = disputed_qty - rev_qty
        new_pending = Decimal("0")
        if new_disputed > 0:
            new_receipt_status = "Discrepancy - Under Review"
            disc_status = "Open"
        else:
            new_receipt_status = "Acknowledged"
            disc_status = "Resolved"

    history = list(issue.get("discrepancy_reviews") or [])
    review_entry = {
        "actor_id": current_user["id"],
        "actor_name": current_user["full_name"],
        "action": payload.action,
        "remarks": remarks,
        "evidence_ref": payload.evidence_ref or "",
        "reversal_txn_id": reversal_txn_id,
        "timestamp": now,
    }
    history.append(review_entry)

    await db["stock_issues"].update_one(
        {"id": issue_id},
        {
            "$set": {
                "receipt_status": new_receipt_status,
                "effective_issued_qty": dec_num(new_eff, 3),
                "acknowledged_qty": dec_num(ack_qty, 3),
                "pending_ack_qty": dec_num(new_pending, 3),
                "disputed_qty": dec_num(new_disputed, 3),
                "discrepancy_reviews": history,
            },
            "$inc": {"version": 1},
        },
    )
    if issue.get("open_discrepancy_id"):
        await db["receipt_discrepancies"].update_one(
            {"id": issue["open_discrepancy_id"]},
            {"$set": {
                "status": disc_status,
                "resolved_by_id": current_user["id"],
                "resolved_by_name": current_user["full_name"],
                "resolution_action": payload.action,
                "resolution_remarks": remarks,
                "reversal_txn_id": reversal_txn_id,
                "updated_at": now,
            }},
        )

    await _sync_requirement_receipt_state(db, req["id"], now)
    await db["requirements"].update_one(
        {"id": req["id"]},
        {"$push": {"timeline": {
            "status": new_receipt_status,
            "actor": current_user["full_name"],
            "timestamp": now,
            "issue_id": issue_id,
            "line_id": issue.get("requirement_line_id"),
            "discrepancy_id": issue.get("open_discrepancy_id"),
            "uom": uom_code,
            "reason": remarks,
            "note": f"Discrepancy action '{payload.action}' on {issue_id}: {remarks}" + (f" (Ledger ref: {reversal_txn_id})" if reversal_txn_id else ""),
        }}},
    )
    await log_audit(current_user, "RECEIPT_DISCREPANCY_REVIEWED", "Requirements", "StockIssue", issue_id, new_value=review_entry, reason=remarks)
    target_uid = issue.get("alternate_recipient_id") or issue.get("issued_to_id") or req["requester_id"]
    await create_notification(
        title=f"Discrepancy update for {req['id']}",
        message=f"Issue {issue_id} discrepancy updated ({payload.action}). Status: {new_receipt_status}.",
        category="Receipt",
        severity="warning" if new_receipt_status != "Acknowledged" else "info",
        target_user_ids=[target_uid],
        entity_type="StockIssue",
        entity_id=issue_id,
        action_url="/requirements?receipt=pending" if new_receipt_status == "Awaiting Acknowledgement" else "/requirements",
    )
    return {
        "issue_id": issue_id,
        "status": new_receipt_status,
        "effective_issued_qty": dec_num(new_eff, 3),
        "disputed_qty": dec_num(new_disputed, 3),
        "pending_ack_qty": dec_num(new_pending, 3),
        "reversal_txn_id": reversal_txn_id,
        "stock_changed": stock_changed,
    }
