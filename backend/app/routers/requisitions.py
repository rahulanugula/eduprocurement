from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, get_config_value, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import enforce_segregation_of_duties, get_current_user, require_roles
from app.routers.budgets import _recompute_budget, post_budget_txn

router = APIRouter(prefix="/api/requisitions", tags=["Purchase Requisitions"])


class PRLineInput(BaseModel):
    requirement_id: Optional[str] = None
    pr_type: Optional[str] = None
    is_emergency: bool = False
    item_id: Optional[str] = ""
    item_name: str
    category: str
    item_type: str = "Consumable"
    description: str = ""
    quantity: float
    unit_of_measurement: str = "Nos"
    estimated_unit_price: float


class PRCreate(BaseModel):
    pr_type: str = "From Requirement"  # From Requirement, Stock Replenishment, Annual Plan Consolidation
    department_id: str
    department_name: str
    budget_id: Optional[str] = None
    procurement_category: str
    justification: str
    required_delivery_date: str
    brand_specific_justification: Optional[str] = ""
    is_emergency: bool = False
    is_single_source: bool = False
    single_source_justification: Optional[str] = ""
    is_planned: bool = False
    app_reference_id: Optional[str] = ""
    attachments: Optional[List[Dict[str, Any]]] = None
    items: List[PRLineInput]
    submit_immediately: bool = True


class PRReview(BaseModel):
    decision: str  # Approve, Reject, Return
    reason: str
    override_splitting_warning: bool = False


async def _determine_procurement_route(
    total_value: float,
    items: List[Dict[str, Any]],
    is_emergency: bool,
    is_single_source: bool,
    is_planned: bool,
    pr_type: str,
) -> Dict[str, Any]:
    thresholds = await get_config_value("procurement_thresholds", {
        "direct_purchase_limit": 15000,
        "simple_enquiry_limit": 50000,
        "principal_approval_limit": 100000,
        "management_approval_limit": 250000,
        "min_quotes_simple": 3,
        "min_quotes_formal": 3,
    })
    direct_lim = float(thresholds.get("direct_purchase_limit", 15000))
    simple_lim = float(thresholds.get("simple_enquiry_limit", 50000))
    principal_lim = float(thresholds.get("principal_approval_limit", 100000))
    mgmt_lim = float(thresholds.get("management_approval_limit", 250000))

    item_types = {it.get("item_type", "Consumable") for it in items}
    if is_emergency:
        route = "Emergency Procurement"
        req_quotes = 1
    elif "Capital Asset" in item_types:
        route = "Capital Asset Procurement"
        req_quotes = int(thresholds.get("min_quotes_formal", 3))
    elif "Service" in item_types:
        route = "Service Procurement"
        req_quotes = 1 if total_value <= direct_lim else int(thresholds.get("min_quotes_simple", 3))
    elif pr_type == "Stock Replenishment":
        route = "Stock Replenishment"
        req_quotes = 1 if total_value <= direct_lim else int(thresholds.get("min_quotes_simple", 3))
    elif is_planned:
        route = "Planned/Annual Procurement"
        req_quotes = int(thresholds.get("min_quotes_formal", 3))
    elif total_value <= direct_lim:
        route = "Direct/Low-Value Purchase"
        req_quotes = 1
    elif total_value <= simple_lim:
        route = "Standard Procurement (Simple Enquiry)"
        req_quotes = int(thresholds.get("min_quotes_simple", 3))
    else:
        route = "Standard Procurement (Formal RFQ)"
        req_quotes = int(thresholds.get("min_quotes_formal", 3))

    if is_single_source:
        req_quotes = 1

    required_approver = "Finance Officer"
    if total_value > mgmt_lim or is_emergency:
        required_approver = "Management/Admin"
    elif total_value > principal_lim:
        required_approver = "Principal"

    return {
        "route": route,
        "required_quotes": req_quotes,
        "required_approver": required_approver,
        "direct_purchase_eligible": total_value <= direct_lim and not is_single_source,
    }


async def _detect_purchase_splitting(
    db: Any, department_id: str, category: str, current_total: float
) -> Optional[Dict[str, Any]]:
    gov = await get_config_value("governance_policies", {"anti_splitting_window_days": 14})
    thresholds = await get_config_value("procurement_thresholds", {"direct_purchase_limit": 15000, "principal_approval_limit": 100000})
    window_days = int(gov.get("anti_splitting_window_days", 14))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=window_days)).isoformat()

    recent_prs = await db["purchase_requisitions"].find({
        "department_id": department_id,
        "procurement_category": category,
        "status": {"$nin": ["Rejected", "Cancelled"]},
    }).to_list(100)

    recent_sum = 0.0
    matched_ids = []
    for p in recent_prs:
        if p.get("created_at", "") >= cutoff:
            recent_sum += float(p.get("total_estimated_value", 0))
            matched_ids.append(p["id"])

    combined = round(recent_sum + current_total, 2)
    direct_lim = float(thresholds.get("direct_purchase_limit", 15000))
    principal_lim = float(thresholds.get("principal_approval_limit", 100000))

    if matched_ids and (
        (current_total <= direct_lim < combined)
        or (current_total <= principal_lim < combined)
    ):
        return {
            "flagged": True,
            "window_days": window_days,
            "related_pr_ids": matched_ids,
            "combined_value": combined,
            "message": (
                f"Anti-Purchase-Splitting Alert: {len(matched_ids)} recent PR(s) ({', '.join(matched_ids)}) "
                f"in {category} bring combined {window_days}-day spend to ₹{combined:,.2f}, exceeding approval threshold."
            ),
        }
    return None


@router.get("")
async def list_requisitions(
    status: Optional[str] = Query(None),
    department_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(require_roles(["Procurement Officer", "Department Head (HOD)", "Store Manager", "Principal", "Management/Admin", "Finance Officer", "System Administrator"])),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if status:
        filt["status"] = status
    if department_id:
        filt["department_id"] = department_id
    roles = set(current_user.get("roles") or [current_user.get("role")])
    if "Department Head (HOD)" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Procurement Officer", "Finance Officer"}):
        assigned = list(set(current_user.get("department_ids") or []) | ({current_user["department_id"]} if current_user.get("department_id") else set()))
        filt["department_id"] = {"$in": assigned}
    docs = await db["purchase_requisitions"].find(filt).sort("created_at", -1).to_list(500)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.get("/{pr_id}")
async def get_requisition(pr_id: str, current_user: Dict[str, Any] = Depends(require_roles(["Procurement Officer", "Department Head (HOD)", "Store Manager", "Principal", "Management/Admin", "Finance Officer", "System Administrator"]))):
    db = get_db()
    doc = await db["purchase_requisitions"].find_one({"id": pr_id})
    if not doc:
        raise HTTPException(status_code=404, detail="Purchase Requisition not found")
    roles = set(current_user.get("roles") or [current_user.get("role")])
    if "Department Head (HOD)" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Procurement Officer", "Finance Officer"}):
        assigned = set(current_user.get("department_ids") or [])
        if current_user.get("department_id"):
            assigned.add(current_user["department_id"])
        if doc.get("department_id") not in assigned:
            raise HTTPException(status_code=404, detail="Purchase Requisition not found")
    doc.pop("_id", None)
    return doc


@router.post("")
async def create_requisition(
    payload: PRCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Department Head (HOD)", "Store Manager", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Purchase Requisition must include at least one line item")

    db = get_db()
    budget = await db["budgets"].find_one({"id": payload.budget_id}) if payload.budget_id else None
    if not budget:
        matching_budgets = await db["budgets"].find({
            "department_id": payload.department_id,
            "category": payload.procurement_category,
        }).sort("fiscal_year", -1).to_list(1)
        if not matching_budgets:
            matching_budgets = await db["budgets"].find({
                "department_id": payload.department_id,
            }).sort("fiscal_year", -1).to_list(1)
        budget = matching_budgets[0] if matching_budgets else None
    if not budget:
        raise HTTPException(
            status_code=404,
            detail=f"No budget is configured for department {payload.department_name}. Add a department budget before creating a PR.",
        )
    _recompute_budget(budget)

    req_ids_linked: List[str] = []
    line_docs: List[Dict[str, Any]] = []
    total_val = 0.0

    for line in payload.items:
        if line.quantity <= 0 or line.estimated_unit_price < 0:
            raise HTTPException(status_code=400, detail="Line quantity must be > 0 and price >= 0")
        if line.requirement_id:
            req = await db["requirements"].find_one({"id": line.requirement_id})
            if not req:
                raise HTTPException(status_code=404, detail=f"Requirement {line.requirement_id} not found")
            if req["status"] not in ("Partially Fulfilled", "Procurement Required"):
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Rule violation: Requirement {line.requirement_id} is '{req['status']}'. "
                        f"Stock Check must be completed first before generating a PR."
                    ),
                )
            remaining_for_pr = round(float(req.get("outstanding_qty", 0)) - float(req.get("pr_linked_qty", 0)), 2)
            if line.quantity > remaining_for_pr:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"Over-procurement blocked for {line.requirement_id}: "
                        f"Only {remaining_for_pr} {req['unit_of_measurement']} remain after stock check/existing PRs "
                        f"(requested PR qty: {line.quantity})."
                    ),
                )
            req_ids_linked.append(line.requirement_id)

        line_total = round(line.quantity * line.estimated_unit_price, 2)
        total_val = round(total_val + line_total, 2)
        line_docs.append({
            "requirement_id": line.requirement_id or "",
            "pr_type": line.pr_type or payload.pr_type,
            "is_emergency": bool(line.is_emergency or payload.is_emergency),
            "item_id": line.item_id or "",
            "item_name": line.item_name,
            "category": line.category,
            "item_type": line.item_type,
            "description": line.description,
            "quantity": line.quantity,
            "unit_of_measurement": line.unit_of_measurement,
            "estimated_unit_price": line.estimated_unit_price,
            "line_total": line_total,
            "po_ordered_qty": 0.0,
        })

    line_pr_types = {line["pr_type"] for line in line_docs}
    effective_pr_type = next(iter(line_pr_types)) if len(line_pr_types) == 1 else "Mixed"
    routing_pr_type = effective_pr_type if effective_pr_type != "Mixed" else "From Requirement"
    is_emergency = any(line["is_emergency"] for line in line_docs)
    routing = await _determine_procurement_route(
        total_val, line_docs, is_emergency, payload.is_single_source, payload.is_planned, routing_pr_type
    )
    splitting = await _detect_purchase_splitting(db, payload.department_id, payload.procurement_category, total_val)

    budget_sufficient = float(budget["available_budget"]) >= total_val
    budget_status = "Within Budget" if budget_sufficient else "Insufficient — Exception Required"

    pr_id = await next_sequence_code("PR", include_year=True, pad=5)
    initial_status = "Submitted" if payload.submit_immediately else "Draft"
    doc = {
        "id": pr_id,
        "pr_number": pr_id,
        "pr_type": effective_pr_type,
        "requirement_ids": list(dict.fromkeys(req_ids_linked)),
        "department_id": payload.department_id,
        "department_name": payload.department_name,
        "budget_id": budget["id"],
        "budget_head_name": budget["budget_head_name"],
        "budget_available_at_creation": budget["available_budget"],
        "budget_status": budget_status,
        "budget_reserved": False,
        "procurement_category": payload.procurement_category,
        "justification": payload.justification,
        "brand_specific_justification": payload.brand_specific_justification or "",
        "required_delivery_date": payload.required_delivery_date,
        "is_emergency": is_emergency,
        "is_single_source": payload.is_single_source,
        "single_source_justification": payload.single_source_justification or "",
        "is_planned": payload.is_planned,
        "app_reference_id": payload.app_reference_id or "",
        "attachments": payload.attachments or [],
        "items": line_docs,
        "total_estimated_value": total_val,
        "procurement_route": routing["route"],
        "required_quotes": routing["required_quotes"],
        "required_approver_role": routing["required_approver"],
        "direct_purchase_eligible": routing["direct_purchase_eligible"],
        "splitting_warning": splitting,
        "status": initial_status,
        "created_by_id": current_user["id"],
        "created_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
        "po_ids": [],
        "rfq_ids": [],
        "timeline": [
            {
                "status": initial_status,
                "actor": current_user["full_name"],
                "timestamp": utc_now_iso(),
                "note": f"PR generated ({routing['route']}). Budget status: {budget_status}",
            }
        ],
    }
    await db["purchase_requisitions"].insert_one(doc)

    # Link PR back to requirements
    for line in line_docs:
        rid = line.get("requirement_id")
        if rid:
            await db["requirements"].update_one(
                {"id": rid},
                {
                    "$inc": {"pr_linked_qty": line["quantity"]},
                    "$addToSet": {"pr_ids": pr_id},
                    "$push": {
                        "timeline": {
                            "status": "PR Linked",
                            "actor": current_user["full_name"],
                            "timestamp": utc_now_iso(),
                            "note": f"Linked {line['quantity']} {line['unit_of_measurement']} to {pr_id}",
                        }
                    },
                },
            )

    if is_emergency or payload.is_single_source or splitting:
        exc_type = "Emergency" if is_emergency else ("Single-Source" if payload.is_single_source else "Policy-Override")
        exc_id = await next_sequence_code("EXC", include_year=False, pad=4)
        await db["exceptions"].insert_one({
            "id": exc_id,
            "exception_number": exc_id,
            "exception_type": exc_type,
            "entity_type": "PurchaseRequisition",
            "entity_id": pr_id,
            "description": splitting["message"] if splitting else f"{exc_type} PR {pr_id}",
            "justification": payload.single_source_justification or payload.justification,
            "financial_impact": total_val,
            "status": "Pending Approval",
            "requested_by_id": current_user["id"],
            "requested_by_name": current_user["full_name"],
            "created_at": utc_now_iso(),
        })

    await log_audit(current_user, "PR_CREATED", "PurchaseRequisitions", "PurchaseRequisition", pr_id, new_value=doc)
    await create_notification(
        title=f"PR Awaiting Budget & Approval: {pr_id}",
        message=f"{payload.department_name} PR for ₹{total_val:,.2f} ({routing['route']}) needs {routing['required_approver']} review.",
        category="Procurement",
        severity="warning" if (not budget_sufficient or is_emergency or splitting) else "info",
        target_roles=["Finance Officer", routing["required_approver"]],
        entity_type="PurchaseRequisition",
        entity_id=pr_id,
        action_url="/requisitions",
    )
    doc.pop("_id", None)
    return doc


@router.put("/{pr_id}/review")
async def review_requisition(
    pr_id: str,
    payload: PRReview,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    pr = await db["purchase_requisitions"].find_one({"id": pr_id})
    if not pr:
        raise HTTPException(status_code=404, detail="PR not found")

    await enforce_segregation_of_duties(current_user, pr["created_by_id"], payload.decision.lower(), "PurchaseRequisition", pr_id)

    if payload.decision == "Approve":
        if pr["status"] not in ("Submitted", "Draft"):
            raise HTTPException(status_code=400, detail=f"Cannot approve PR in '{pr['status']}' status")
        if pr.get("splitting_warning") and not payload.override_splitting_warning:
            raise HTTPException(
                status_code=400,
                detail="Purchase-splitting alert detected. Confirm explicit override with Principal/Management justification to approve.",
            )
        # Re-check budget availability before reserving
        budget = await db["budgets"].find_one({"id": pr["budget_id"]})
        if not budget:
            raise HTTPException(status_code=404, detail="Budget not found")
        _recompute_budget(budget)
        if float(budget["available_budget"]) < float(pr["total_estimated_value"]):
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Insufficient available budget (₹{budget['available_budget']:,.2f} < ₹{pr['total_estimated_value']:,.2f}). "
                    f"Approve a Budget Transfer or Budget Exception first."
                ),
            )
        await post_budget_txn(
            pr["budget_id"], "RESERVE", pr["total_estimated_value"],
            "PurchaseRequisition", pr_id, current_user,
            f"Budget reserved on PR approval ({pr_id})",
        )
        new_status = "Approved"
    elif payload.decision == "Reject":
        new_status = "Rejected"
    elif payload.decision == "Return":
        new_status = "Returned for Modification"
    else:
        raise HTTPException(status_code=400, detail="Decision must be Approve, Reject, or Return")

    # Release linked requirement pr_linked_qty if rejected
    if new_status == "Rejected":
        for line in pr.get("items", []):
            if line.get("requirement_id"):
                await db["requirements"].update_one(
                    {"id": line["requirement_id"]},
                    {"$inc": {"pr_linked_qty": -float(line["quantity"])}},
                )

    tl = {
        "status": new_status,
        "actor": current_user["full_name"],
        "timestamp": utc_now_iso(),
        "note": payload.reason,
    }
    await db["purchase_requisitions"].update_one(
        {"id": pr_id},
        {
            "$set": {
                "status": new_status,
                "budget_reserved": (new_status == "Approved"),
                "budget_status": "Reserved" if new_status == "Approved" else pr.get("budget_status"),
                "approved_by": current_user["full_name"] if new_status == "Approved" else None,
                "approved_at": utc_now_iso() if new_status == "Approved" else None,
                "review_reason": payload.reason,
                "updated_at": utc_now_iso(),
            },
            "$push": {"timeline": tl},
        },
    )
    await log_audit(
        current_user, f"PR_{payload.decision.upper()}", "PurchaseRequisitions", "PurchaseRequisition", pr_id,
        previous_value=pr["status"], new_value=new_status, reason=payload.reason,
    )
    if new_status == "Approved":
        await create_notification(
            title=f"PR Approved & Budget Reserved: {pr_id}",
            message=f"{pr_id} (₹{pr['total_estimated_value']:,.2f}) approved via {pr['procurement_route']}. Proceed to RFQ / PO.",
            category="Procurement",
            severity="info",
            target_roles=["Procurement Officer"],
            entity_type="PurchaseRequisition",
            entity_id=pr_id,
            action_url="/sourcing",
        )
    updated = await db["purchase_requisitions"].find_one({"id": pr_id})
    updated.pop("_id", None)
    return updated
