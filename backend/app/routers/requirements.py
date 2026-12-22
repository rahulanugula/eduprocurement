from typing import Any, Dict, List, Optional
import math
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import (
    enforce_segregation_of_duties, get_current_user, require_roles,
    get_effective_roles, require_requirement_scope,
)
from app.routers.inventory import post_stock_ledger

router = APIRouter(prefix="/api/requirements", tags=["Requirements & Stock Check"])


class RequirementLineCreate(BaseModel):
    item_id: Optional[str] = None
    item_name: str
    category: Optional[str] = None
    item_type: Optional[str] = None
    description: str = ""
    quantity: float
    unit_of_measurement: Optional[str] = None


class RequirementCreate(BaseModel):
    item_id: Optional[str] = None
    item_name: str = ""
    category: str = ""
    item_type: str = "Consumable"  # Consumable, Returnable, Capital Asset, Service
    description: str = ""
    quantity: float = 0
    unit_of_measurement: str = "Nos"
    purpose: str = ""
    required_by_date: str = ""
    priority: str = "Normal"  # Low, Normal, High, Urgent, Emergency
    estimated_unit_cost: Optional[float] = 0.0
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    preferred_store_id: Optional[str] = None
    is_planned: bool = False
    app_reference_id: Optional[str] = None
    unplanned_reason: Optional[str] = ""
    attachments: Optional[List[Dict[str, Any]]] = None
    submit_immediately: bool = True
    lines: Optional[List[RequirementLineCreate]] = None


class RequirementReview(BaseModel):
    decision: str  # Approve, Reject, Return, Cancel
    reason: str


class StockCheckAction(BaseModel):
    store_id: str
    action: str = "issue"  # issue, reserve, propose_substitute
    issue_qty: Optional[float] = None
    substitute_item_id: Optional[str] = None
    is_returnable: bool = False
    expected_return_date: Optional[str] = None
    remarks: Optional[str] = ""


class SubstituteDecision(BaseModel):
    accepted: bool
    remarks: str = ""


class ReceiptReport(BaseModel):
    received_qty: float
    condition: str = "Good"
    discrepancy_type: Optional[str] = None
    remarks: str = ""


@router.get("")
async def list_requirements(
    status: Optional[str] = Query(None),
    department_id: Optional[str] = Query(None),
    for_procurement_only: bool = Query(False),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if status:
        filt["status"] = status
    if department_id:
        filt["department_id"] = department_id
    if for_procurement_only:
        filt["status"] = {"$in": ["Partially Fulfilled", "Procurement Required"]}
    roles = set(get_effective_roles(current_user))
    if "Requester" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal"}):
        filt["requester_id"] = current_user["id"]
    elif "Department Head (HOD)" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal"}):
        dept_ids = list(set(current_user.get("department_ids") or []) | ({current_user["department_id"]} if current_user.get("department_id") else set()))
        filt["department_id"] = {"$in": dept_ids}
    elif "Store Manager" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal"}):
        filt["status"] = {"$in": ["Approved", "Stock Check", "Stock Reserved", "Partially Fulfilled", "Pending Stock", "Issued - Awaiting Acknowledgement", "Receipt Discrepancy - Under Review"]}
    docs = await db["requirements"].find(filt).sort("created_at", -1).to_list(500)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.get("/{req_id}")
async def get_requirement(req_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    doc = await db["requirements"].find_one({"id": req_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Requirement not found")
    require_requirement_scope(current_user, doc)
    doc.pop("_id", None)
    return doc


@router.post("")
async def create_requirement(
    payload: RequirementCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    requested_lines = payload.lines or [RequirementLineCreate(
        item_id=payload.item_id, item_name=payload.item_name, category=payload.category,
        item_type=payload.item_type, description=payload.description,
        quantity=payload.quantity, unit_of_measurement=payload.unit_of_measurement,
    )]
    if not requested_lines or len(requested_lines) > 50:
        raise HTTPException(status_code=400, detail="A requirement must contain 1 to 50 lines")
    if payload.submit_immediately:
        try:
            due = date.fromisoformat(payload.required_by_date)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="A valid required-by date is required")
        if due < date.today():
            raise HTTPException(status_code=400, detail="A new requirement cannot be backdated")
    canonical_lines = []
    for index, line in enumerate(requested_lines, 1):
        if not math.isfinite(line.quantity) or line.quantity <= 0:
            raise HTTPException(status_code=400, detail=f"Line {index}: quantity must be finite and positive")
        item = await db["inventory_items"].find_one({"id": line.item_id, "is_active": {"$ne": False}}) if line.item_id else None
        if line.item_id and not item:
            raise HTTPException(status_code=400, detail=f"Line {index}: selected catalogue item is unavailable")
        name = (item.get("name") if item else line.item_name or "").strip()
        uom = item.get("unit_of_measurement") if item else (line.unit_of_measurement or "").strip()
        category = item.get("category") if item else (line.category or "Unclassified").strip()
        item_type = item.get("item_type") if item else (line.item_type or "Unclassified").strip()
        if not name or len(name) > 200 or not uom:
            raise HTTPException(status_code=400, detail=f"Line {index}: item description and unit are required")
        if uom.strip().casefold() in {"nos", "no", "pcs", "pc", "pieces", "number of items"} and not float(line.quantity).is_integer():
            raise HTTPException(status_code=400, detail=f"Line {index}: count quantities must be whole numbers")
        canonical_lines.append({
            "id": f"pending-L{index:03d}",
            "line_number": index, "item_id": item.get("id") if item else None,
            "item_name": name, "category": category, "item_type": item_type,
            "description": line.description, "quantity": float(line.quantity),
            "unit_of_measurement": uom, "status": "Draft",
            "issued_qty": 0.0, "reserved_qty": 0.0,
        })
    req_id = await next_sequence_code("REQ", include_year=True, pad=5)
    for line in canonical_lines:
        line["id"] = f"{req_id}-L{line['line_number']:03d}"
    roles = set(get_effective_roles(current_user))
    dept_id = current_user.get("department_id", "DEP-GEN") if "Requester" in roles else (payload.department_id or current_user.get("department_id", "DEP-GEN"))
    if "Requester" in roles and payload.department_id and payload.department_id != dept_id and payload.department_id not in (current_user.get("department_ids") or []):
        raise HTTPException(status_code=403, detail="Department is not assigned to this requester")
    dept_name = current_user.get("department_name", "General Administration") if "Requester" in roles else (payload.department_name or current_user.get("department_name", "General Administration"))
    unit_cost = 0.0
    total_cost = 0.0
    first_line = canonical_lines[0]

    initial_status = "Submitted" if payload.submit_immediately else "Draft"
    doc = {
        "id": req_id,
        "requirement_number": req_id,
        "requester_id": current_user["id"],
        "requester_name": current_user["full_name"],
        "department_id": dept_id,
        "department_name": dept_name,
        "lines": canonical_lines,
        "item_id": first_line["item_id"] or "",
        "item_name": first_line["item_name"],
        "category": first_line["category"],
        "item_type": first_line["item_type"],
        "description": first_line["description"],
        "quantity": first_line["quantity"],
        "unit_of_measurement": first_line["unit_of_measurement"],
        "purpose": payload.purpose,
        "required_by_date": payload.required_by_date,
        "priority": payload.priority,
        "estimated_unit_cost": unit_cost,
        "estimated_total_cost": total_cost,
        "preferred_store_id": payload.preferred_store_id or "STR-CENTRAL",
        "is_planned": payload.is_planned,
        "app_reference_id": payload.app_reference_id or "",
        "unplanned_reason": payload.unplanned_reason or "",
        "attachments": payload.attachments or [],
        "status": initial_status,
        "issued_qty": 0.0,
        "reserved_qty": 0.0,
        "outstanding_qty": first_line["quantity"],
        "pr_linked_qty": 0.0,
        "pr_ids": [],
        "issue_ids": [],
        "substitute_proposal": None,
        "timeline": [
            {
                "status": initial_status,
                "actor": current_user["full_name"],
                "timestamp": utc_now_iso(),
                "note": "Requirement raised" if initial_status == "Submitted" else "Saved as draft",
            }
        ],
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    await db["requirements"].insert_one(doc)
    await log_audit(current_user, "REQUIREMENT_CREATED", "Requirements", "Requirement", req_id, new_value=doc)

    if initial_status == "Submitted":
        await create_notification(
            title=f"New Requirement Submitted: {req_id}",
            message=f"{current_user['full_name']} ({dept_name}) requested {payload.quantity} {payload.unit_of_measurement} of {payload.item_name}.",
            category="Requirements",
            severity="warning" if payload.priority in ("Urgent", "Emergency") else "info",
            target_roles=["Department Head (HOD)", "Principal", "Management/Admin"],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
    doc.pop("_id", None)
    return doc


@router.put("/{req_id}/submit")
async def submit_requirement(req_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    require_requirement_scope(current_user, req)
    if req["status"] not in ("Draft", "Returned for Modification"):
        raise HTTPException(status_code=400, detail=f"Cannot submit requirement in '{req['status']}' status")
    if req["requester_id"] != current_user["id"] and not set(get_effective_roles(current_user)).intersection({"System Administrator", "Management/Admin"}):
        raise HTTPException(status_code=403, detail="Only the requester can submit this draft")

    tl_entry = {
        "status": "Submitted",
        "actor": current_user["full_name"],
        "timestamp": utc_now_iso(),
        "note": "Submitted for HOD review",
    }
    await db["requirements"].update_one(
        {"id": req_id},
        {"$set": {"status": "Submitted", "updated_at": utc_now_iso()}, "$push": {"timeline": tl_entry}},
    )
    await log_audit(current_user, "REQUIREMENT_SUBMITTED", "Requirements", "Requirement", req_id, previous_value=req["status"], new_value="Submitted")
    await create_notification(
        title=f"Requirement Awaiting Review: {req_id}",
        message=f"{req['item_name']} ({req['quantity']} {req['unit_of_measurement']}) submitted for HOD approval.",
        category="Requirements",
        severity="info",
        target_roles=["Department Head (HOD)", "Principal"],
        entity_type="Requirement",
        entity_id=req_id,
        action_url="/requirements",
    )
    updated = await db["requirements"].find_one({"id": req_id})
    updated.pop("_id", None)
    return updated


@router.put("/{req_id}/review")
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
    reason = (payload.reason or "").strip()
    if payload.decision in {"Reject", "Return", "Cancel"} and not reason:
        raise HTTPException(status_code=400, detail="A reason is required for this decision")

    if payload.decision != "Cancel":
        await enforce_segregation_of_duties(current_user, req["requester_id"], payload.decision.lower(), "Requirement", req_id)

    status_map = {
        "Approve": "Stock Check",
        "Reject": "Rejected",
        "Return": "Returned for Modification",
        "Cancel": "Cancelled",
    }
    if payload.decision not in status_map:
        raise HTTPException(status_code=400, detail="Decision must be Approve, Reject, Return, or Cancel")

    if payload.decision == "Approve" and req["status"] not in ("Submitted", "Under Review"):
        raise HTTPException(status_code=400, detail=f"Requirement in status '{req['status']}' cannot be approved")

    new_status = status_map[payload.decision]
    tl_entries = []
    if payload.decision == "Approve":
        tl_entries.append({
            "status": "Approved",
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
                "note": f"HOD Approved: {reason}",
        })
        tl_entries.append({
            "status": "Stock Check",
            "actor": "System Workflow",
            "timestamp": utc_now_iso(),
            "note": "Routed to Store Manager for mandatory Stock Check before any procurement.",
        })
    else:
        tl_entries.append({
            "status": new_status,
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
            "note": reason,
        })

    await db["requirements"].update_one(
        {"id": req_id},
        {
            "$set": {
                "status": new_status,
                "approved_by": current_user["full_name"] if payload.decision == "Approve" else req.get("approved_by"),
                "approved_at": utc_now_iso() if payload.decision == "Approve" else req.get("approved_at"),
                "review_reason": reason,
                "updated_at": utc_now_iso(),
            },
            "$push": {"timeline": {"$each": tl_entries}},
        },
    )
    await log_audit(
        current_user, f"REQUIREMENT_{payload.decision.upper()}", "Requirements", "Requirement", req_id,
        previous_value=req["status"], new_value=new_status, reason=reason,
    )
    if payload.decision == "Approve":
        await create_notification(
            title=f"Stock Check Required: {req_id}",
            message=f"{req['item_name']} ({req['quantity']} {req['unit_of_measurement']}) approved. Check store inventory before purchasing.",
            category="Inventory",
            severity="info",
            target_roles=["Store Manager"],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
    else:
        await create_notification(
            title=f"Requirement {new_status}: {req_id}",
            message=f"Your requirement for {req['item_name']} was marked '{new_status}'. Reason: {reason}",
            category="Requirements",
            severity="warning" if new_status == "Rejected" else "info",
            target_user_ids=[req["requester_id"]],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
    updated = await db["requirements"].find_one({"id": req_id})
    updated.pop("_id", None)
    return updated


@router.get("/{req_id}/stock-availability")
async def preview_stock_availability(req_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    """Inspect real-time stock across stores for a requirement without modifying stock."""
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    require_requirement_scope(current_user, req)
    if not set(get_effective_roles(current_user)).intersection({"Store Manager", "System Administrator", "Management/Admin"}):
        raise HTTPException(status_code=403, detail="Store availability is restricted to authorized store roles")

    matched_item = None
    if req.get("item_id"):
        matched_item = await db["inventory_items"].find_one({"id": req["item_id"]})
    if not matched_item:
        matched_item = await db["inventory_items"].find_one(
            {"name": {"$regex": req["item_name"].strip(), "$options": "i"}}
        )

    stores = await db["store_locations"].find({}).to_list(50)
    store_lookup = {s["id"]: s["name"] for s in stores}
    store_breakdown = []
    total_available = 0.0
    if matched_item:
        for sid, bal in (matched_item.get("store_balances") or {}).items():
            avail = max(0.0, float(bal.get("on_hand", 0)) - float(bal.get("reserved", 0)) - float(bal.get("quarantine", 0)))
            total_available += avail
            store_breakdown.append({
                "store_id": sid,
                "store_name": store_lookup.get(sid, sid),
                "on_hand": float(bal.get("on_hand", 0)),
                "reserved": float(bal.get("reserved", 0)),
                "quarantine": float(bal.get("quarantine", 0)),
                "available": round(avail, 2),
            })

    needed = float(req.get("outstanding_qty", req["quantity"]))
    if total_available >= needed and needed > 0 and req.get("item_type") != "Service":
        scenario = "Scenario A — Full Availability (Internal Fulfilment)"
    elif total_available > 0 and req.get("item_type") != "Service":
        scenario = f"Scenario B — Partial Availability (Issue {total_available}, Procure {round(needed - total_available, 2)})"
    else:
        scenario = f"Scenario C — No Stock Available (Procure full {needed})"

    return {
        "requirement_id": req_id,
        "matched_item_id": matched_item["id"] if matched_item else None,
        "matched_item_code": matched_item["item_code"] if matched_item else None,
        "matched_item_name": matched_item["name"] if matched_item else None,
        "requested_qty": req["quantity"],
        "outstanding_qty": needed,
        "total_available": round(total_available, 2),
        "recommended_scenario": scenario,
        "store_breakdown": store_breakdown,
    }


@router.post("/{req_id}/stock-check")
async def execute_stock_check(
    req_id: str,
    payload: StockCheckAction,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    """
    Core EduProcure Business Rule:
    - Scenario A: Full stock -> Issue full qty -> Status = Fulfilled (no purchase).
    - Scenario B: Partial stock -> Issue available -> Outstanding qty only goes to Procurement Required.
    - Scenario C: Zero stock -> Outstanding full qty goes to Procurement Required.
    - Also supports stock reservation and substitute proposal.
    """
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    if req["status"] not in ("Stock Check", "Approved", "Partially Fulfilled"):
        raise HTTPException(status_code=400, detail=f"Stock check not valid when status is '{req['status']}'")

    if payload.action == "propose_substitute":
        if not payload.substitute_item_id:
            raise HTTPException(status_code=400, detail="Substitute item ID is required")
        sub_item = await db["inventory_items"].find_one({"id": payload.substitute_item_id})
        if not sub_item:
            raise HTTPException(status_code=404, detail="Substitute item not found")
        proposal = {
            "substitute_item_id": sub_item["id"],
            "substitute_item_code": sub_item["item_code"],
            "substitute_item_name": sub_item["name"],
            "available_qty": sub_item.get("available_qty", 0),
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
            message=f"Store proposed '{sub_item['name']}' instead of '{req['item_name']}'. Please accept or decline.",
            category="Requirements",
            severity="info",
            target_user_ids=[req["requester_id"]],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
        updated = await db["requirements"].find_one({"id": req_id})
        updated.pop("_id", None)
        return updated

    # Find linked or matching item
    item_id = req.get("item_id")
    item = await db["inventory_items"].find_one({"id": item_id}) if item_id else None
    if not item:
        item = await db["inventory_items"].find_one({"name": {"$regex": req["item_name"].strip(), "$options": "i"}})

    needed = float(req.get("outstanding_qty", req["quantity"]))
    bal = (item.get("store_balances") or {}).get(payload.store_id) if item else None
    avail_in_store = max(0.0, float(bal.get("on_hand", 0)) - float(bal.get("reserved", 0)) - float(bal.get("quarantine", 0))) if bal else 0.0

    # Services or non-stock items bypass physical issue straight to Procurement Required
    if req.get("item_type") == "Service" or not item or avail_in_store <= 0 or (payload.issue_qty is not None and payload.issue_qty == 0):
        tl = {
            "status": "Procurement Required",
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
            "note": f"Scenario C — Zero usable store stock in {payload.store_id}. Outstanding qty {needed} routed for PR. {payload.remarks or ''}",
        }
        await db["requirements"].update_one(
            {"id": req_id},
            {"$set": {"status": "Procurement Required", "updated_at": utc_now_iso()}, "$push": {"timeline": tl}},
        )
        await log_audit(current_user, "STOCK_CHECK_NONE", "Requirements", "Requirement", req_id, new_value={"outstanding_qty": needed}, reason=payload.remarks)
        await create_notification(
            title=f"Procurement Required: {req_id}",
            message=f"No stock available for {req['item_name']} ({needed} {req['unit_of_measurement']}). Ready for PR generation.",
            category="Procurement",
            severity="info",
            target_roles=["Procurement Officer"],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requisitions",
        )
        updated = await db["requirements"].find_one({"id": req_id})
        updated.pop("_id", None)
        return updated

    qty_to_process = min(needed, avail_in_store) if payload.issue_qty is None else min(float(payload.issue_qty), needed, avail_in_store)
    if qty_to_process <= 0:
        raise HTTPException(status_code=400, detail="Issue/reserve quantity must be positive")

    new_outstanding = round(needed - qty_to_process, 2)

    if payload.action == "reserve":
        await post_stock_ledger(
            item_id=item["id"],
            store_id=payload.store_id,
            txn_type="RESERVE",
            qty_delta=qty_to_process,
            actor=current_user,
            reference_type="Requirement",
            reference_id=req_id,
            remarks=f"Stock reserved for {req_id}: {payload.remarks or ''}",
        )
        new_status = "Stock Reserved" if new_outstanding == 0 else "Partially Fulfilled"
        tl = {
            "status": new_status,
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
            "note": f"Reserved {qty_to_process} {req['unit_of_measurement']} in {payload.store_id}. Outstanding for PR: {new_outstanding}.",
        }
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {
                    "item_id": item["id"],
                    "reserved_qty": round(float(req.get("reserved_qty", 0)) + qty_to_process, 2),
                    "reserved_store_id": payload.store_id,
                    "outstanding_qty": new_outstanding,
                    "status": new_status,
                    "updated_at": utc_now_iso(),
                },
                "$push": {"timeline": tl},
            },
        )
        await create_notification(
            title=f"Stock Ready for Collection: {req_id}",
            message=f"{qty_to_process} {req['unit_of_measurement']} of {item['name']} reserved for pickup at {payload.store_id}.",
            category="Inventory",
            severity="info",
            target_user_ids=[req["requester_id"]],
            entity_type="Requirement",
            entity_id=req_id,
            action_url="/requirements",
        )
    else:
        issue_id = await next_sequence_code("ISS", include_year=True, pad=5)
        await post_stock_ledger(
            item_id=item["id"],
            store_id=payload.store_id,
            txn_type="STOCK_OUT",
            qty_delta=-qty_to_process,
            actor=current_user,
            reference_type="Requirement",
            reference_id=req_id,
            remarks=f"Internal issue {issue_id} for {req_id}: {payload.remarks or ''}",
            extra={"issue_id": issue_id, "department_name": req["department_name"], "issued_to_name": req["requester_name"]},
        )
        is_ret = payload.is_returnable or req.get("item_type") == "Returnable"
        await db["stock_issues"].insert_one({
            "id": issue_id,
            "issue_number": issue_id,
            "item_id": item["id"],
            "item_name": item["name"],
            "store_id": payload.store_id,
            "unit_of_measurement": req["unit_of_measurement"],
            "quantity": qty_to_process,
            "returned_qty": 0.0,
            "is_returnable": is_ret,
            "expected_return_date": payload.expected_return_date,
            "department_name": req["department_name"],
            "issued_to_name": req["requester_name"],
            "issued_to_id": req.get("requester_id"),
            "reference_type": "Requirement",
            "reference_id": req_id,
            "status": "Pending Return" if is_ret else "Issued",
            "receipt_status": "Awaiting Acknowledgement",
            "acknowledged_qty": 0.0,
            "issued_by": current_user["full_name"],
            "issued_by_id": current_user["id"],
            "issued_at": utc_now_iso(),
        })
        new_issued = round(float(req.get("issued_qty", 0)) + qty_to_process, 2)
        new_status = "Issued - Awaiting Acknowledgement" if new_outstanding == 0 else "Partially Fulfilled"
        scenario_label = "Scenario A — Full Availability" if new_outstanding == 0 else "Scenario B — Partial Availability"
        tl = {
            "status": new_status,
            "actor": current_user["full_name"],
            "timestamp": utc_now_iso(),
            "note": f"{scenario_label}: Issued {qty_to_process} ({issue_id}). Outstanding for procurement: {new_outstanding}.",
        }
        await db["requirements"].update_one(
            {"id": req_id},
            {
                "$set": {
                    "item_id": item["id"],
                    "issued_qty": new_issued,
                    "outstanding_qty": new_outstanding,
                    "status": new_status,
                    "updated_at": utc_now_iso(),
                },
                "$push": {"issue_ids": issue_id, "timeline": tl},
            },
        )
        await log_audit(
            current_user, "STOCK_ISSUED_FOR_REQ", "Requirements", "Requirement", req_id,
            new_value={"issue_id": issue_id, "issued_qty": qty_to_process, "outstanding_qty": new_outstanding},
            reason=payload.remarks,
        )
        if new_outstanding > 0:
            await create_notification(
                title=f"Partial Issue & Shortfall PR Needed: {req_id}",
                message=f"Issued {qty_to_process} of {req['quantity']}. Generate PR for ONLY the remaining {new_outstanding} {req['unit_of_measurement']}.",
                category="Procurement",
                severity="warning",
                target_roles=["Procurement Officer"],
                entity_type="Requirement",
                entity_id=req_id,
                action_url="/requisitions",
            )

    updated = await db["requirements"].find_one({"id": req_id})
    updated.pop("_id", None)
    return updated


@router.post("/{req_id}/issue-reserved")
async def issue_reserved_stock(
    req_id: str,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    require_requirement_scope(current_user, req)
    res_qty = float(req.get("reserved_qty", 0))
    if res_qty <= 0:
        raise HTTPException(status_code=400, detail="No reserved stock to issue")
    store_id = req.get("reserved_store_id") or req.get("preferred_store_id") or "STR-CENTRAL"
    issue_id = await next_sequence_code("ISS", include_year=True, pad=5)
    await post_stock_ledger(
        item_id=req["item_id"],
        store_id=store_id,
        txn_type="STOCK_OUT",
        qty_delta=-res_qty,
        actor=current_user,
        reference_type="Requirement",
        reference_id=req_id,
        remarks=f"Issued reserved stock ({issue_id}) for {req_id}",
        extra={"consume_reserved": res_qty, "issue_id": issue_id},
    )
    is_returnable = req.get("item_type") == "Returnable"
    await db["stock_issues"].insert_one({
        "id": issue_id, "issue_number": issue_id, "item_id": req["item_id"],
        "item_name": req["item_name"], "store_id": store_id, "quantity": res_qty,
        "unit_of_measurement": req.get("unit_of_measurement", ""),
        "returned_qty": 0.0, "is_returnable": is_returnable,
        "expected_return_date": None, "department_name": req.get("department_name", ""),
        "issued_to_name": req.get("requester_name", ""), "issued_to_id": req.get("requester_id"),
        "reference_type": "Requirement", "reference_id": req_id,
        "status": "Pending Return" if is_returnable else "Issued",
        "receipt_status": "Awaiting Acknowledgement", "acknowledged_qty": 0.0,
        "issued_by": current_user["full_name"], "issued_by_id": current_user["id"],
        "issued_at": utc_now_iso(),
    })
    new_issued = round(float(req.get("issued_qty", 0)) + res_qty, 2)
    new_status = "Issued - Awaiting Acknowledgement" if float(req.get("outstanding_qty", 0)) == 0 else "Partially Fulfilled"
    tl = {
        "status": new_status,
        "actor": current_user["full_name"],
        "timestamp": utc_now_iso(),
        "note": f"Handed over {res_qty} reserved units ({issue_id}).",
    }
    await db["requirements"].update_one(
        {"id": req_id},
        {
            "$set": {"reserved_qty": 0.0, "issued_qty": new_issued, "status": new_status, "updated_at": utc_now_iso()},
            "$push": {"issue_ids": issue_id, "timeline": tl},
        },
    )
    updated = await db["requirements"].find_one({"id": req_id})
    updated.pop("_id", None)
    return updated


@router.put("/{req_id}/substitute-decision")
async def decide_substitute(
    req_id: str,
    payload: SubstituteDecision,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req or not req.get("substitute_proposal"):
        raise HTTPException(status_code=404, detail="Substitute proposal not found")
    prop = dict(req["substitute_proposal"])
    prop["status"] = "Accepted" if payload.accepted else "Declined"
    prop["decision_by"] = current_user["full_name"]
    prop["decision_at"] = utc_now_iso()
    prop["decision_remarks"] = payload.remarks

    updates: Dict[str, Any] = {"substitute_proposal": prop, "updated_at": utc_now_iso()}
    if payload.accepted:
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
    updated.pop("_id", None)
    return updated


@router.put("/{req_id}/close")
async def close_requirement(req_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    req = await db["requirements"].find_one({"id": req_id})
    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")
    require_requirement_scope(current_user, req)
    if not set(get_effective_roles(current_user)).intersection({"System Administrator", "Management/Admin", "Principal"}):
        raise HTTPException(status_code=403, detail="Only an authorized closure role may close a requirement")
    issues = await db["stock_issues"].find({"reference_type": "Requirement", "reference_id": req_id}).to_list(500)
    if any(issue.get("receipt_status") != "Acknowledged" for issue in issues):
        raise HTTPException(status_code=409, detail="All issued quantities must be independently acknowledged before closure")
    if req["status"] != "Fulfilled":
        raise HTTPException(status_code=400, detail="Only fulfilled requirements can be closed")
    tl = {"status": "Closed", "actor": current_user["full_name"], "timestamp": utc_now_iso(), "note": "Requirement closed"}
    await db["requirements"].update_one({"id": req_id}, {"$set": {"status": "Closed", "updated_at": utc_now_iso()}, "$push": {"timeline": tl}})
    updated = await db["requirements"].find_one({"id": req_id})
    updated.pop("_id", None)
    return updated


@router.post("/issues/{issue_id}/receipt")
async def acknowledge_internal_receipt(
    issue_id: str,
    payload: ReceiptReport,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Recipient-side receipt event. This endpoint deliberately does not touch stock."""
    db = get_db()
    issue = await db["stock_issues"].find_one({"id": issue_id, "reference_type": "Requirement"})
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    req = await db["requirements"].find_one({"id": issue.get("reference_id")})
    if not req:
        raise HTTPException(status_code=404, detail="Issue not found")
    require_requirement_scope(current_user, req)
    if issue.get("receipt_status") and issue.get("receipt_status") != "Awaiting Acknowledgement":
        raise HTTPException(status_code=409, detail="This issue already has a receipt report")
    if current_user.get("id") != issue.get("issued_to_id", req.get("requester_id")):
        raise HTTPException(status_code=403, detail="Only the designated recipient may report receipt")
    quantity = float(issue.get("quantity", 0))
    received = float(payload.received_qty)
    if received < 0 or received > quantity:
        raise HTTPException(status_code=400, detail="Received quantity must be between zero and the issued quantity")
    is_count = str(issue.get("unit_of_measurement", req.get("unit_of_measurement", "Nos"))).lower() in {"nos", "no", "pcs", "pc", "pieces", "number of items"}
    if is_count and not received.is_integer():
        raise HTTPException(status_code=400, detail="Count-based receipt quantity must be a whole number")
    if received == quantity and payload.condition == "Good" and not payload.discrepancy_type:
        receipt_status = "Acknowledged"
    else:
        if not (payload.discrepancy_type or "").strip() or not (payload.remarks or "").strip():
            raise HTTPException(status_code=400, detail="A discrepancy type and explanation are required")
        receipt_status = "Discrepancy - Under Review"
    now = utc_now_iso()
    receipt_id = await next_sequence_code("RCP", include_year=True, pad=5)
    event = {
        "id": receipt_id, "issue_id": issue_id, "requirement_id": req["id"],
        "recipient_id": current_user["id"], "recipient_name": current_user["full_name"],
        "issued_qty": quantity, "received_qty": received,
        "unit_of_measurement": issue.get("unit_of_measurement", req.get("unit_of_measurement", "")),
        "condition": payload.condition, "discrepancy_type": payload.discrepancy_type,
        "remarks": payload.remarks.strip(), "status": receipt_status, "created_at": now,
    }
    await db["receipt_acknowledgements"].insert_one(event)
    await db["stock_issues"].update_one({"id": issue_id}, {"$set": {
        "receipt_status": "Acknowledged" if receipt_status == "Acknowledged" else "Discrepancy - Under Review",
        "acknowledged_qty": received if receipt_status == "Acknowledged" else 0,
        "receipt_ref": receipt_id,
    }})
    await log_audit(current_user, "INTERNAL_RECEIPT_REPORTED", "Requirements", "StockIssue", issue_id,
                    new_value=event, reason=payload.remarks)
    if receipt_status != "Acknowledged":
        await create_notification(
            title=f"Receipt discrepancy reported: {req['id']}",
            message=f"The recipient reported a discrepancy for issue {issue_id}. Store review is required.",
            category="Requirements", severity="warning",
            target_roles=["Store Manager", "Management/Admin"],
            entity_type="StockIssue", entity_id=issue_id, action_url="/requirements",
        )
        await db["requirements"].update_one({"id": req["id"]}, {"$set": {"receipt_status": "Discrepancy - Under Review"}})
    else:
        pending = await db["stock_issues"].count_documents({
            "reference_type": "Requirement", "reference_id": req["id"],
            "receipt_status": {"$ne": "Acknowledged"},
        })
        if pending == 0 and float(req.get("outstanding_qty", 0)) == 0:
            await db["requirements"].update_one({"id": req["id"]}, {"$set": {
                "status": "Fulfilled", "receipt_status": "Acknowledged", "updated_at": now,
            }})
    return {"receipt_id": receipt_id, "status": receipt_status, "stock_changed": False}
