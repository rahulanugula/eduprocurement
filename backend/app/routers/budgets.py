import uuid
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import (
    enforce_segregation_of_duties,
    get_current_user,
    get_effective_roles,
    get_user_assigned_departments,
    require_roles,
)

router = APIRouter(prefix="/api/budgets", tags=["Budget Management"])


class BudgetCreate(BaseModel):
    fiscal_year: str = "FY 2026-27"
    department_id: str
    department_name: str
    category: str
    budget_head_name: str
    approved_budget: float
    notes: Optional[str] = ""


class BudgetTransferRequest(BaseModel):
    from_budget_id: str
    to_budget_id: str
    amount: float
    reason: str


class BudgetExceptionApproval(BaseModel):
    budget_id: str
    additional_amount: float
    reference_pr_id: str
    justification: str


def _recompute_budget(b: Dict[str, Any]) -> Dict[str, Any]:
    approved = float(b.get("approved_budget", 0))
    reserved = float(b.get("reserved_budget", 0))
    committed = float(b.get("committed_expenditure", 0))
    actual = float(b.get("actual_expenditure", 0))
    available = round(approved - reserved - committed - actual, 2)
    b["available_budget"] = available
    utilized = reserved + committed + actual
    b["utilization_pct"] = round((utilized / approved * 100), 1) if approved > 0 else 0.0
    return b


async def post_budget_txn(
    budget_id: str,
    txn_type: str,  # ALLOCATE, RESERVE, RELEASE_RESERVE, COMMIT, RELEASE_COMMIT, ACTUAL_SPEND, TRANSFER_IN, TRANSFER_OUT, EXCEPTION_INCREASE
    amount: float,
    reference_type: str,
    reference_id: str,
    actor: Dict[str, Any],
    notes: str = "",
) -> Dict[str, Any]:
    db = get_db()
    b = await db["budgets"].find_one({"id": budget_id})
    if not b:
        raise HTTPException(status_code=404, detail=f"Budget {budget_id} not found")

    if txn_type in ("ALLOCATE", "TRANSFER_IN", "EXCEPTION_INCREASE"):
        b["approved_budget"] = round(float(b.get("approved_budget", 0)) + amount, 2)
    elif txn_type == "TRANSFER_OUT":
        _recompute_budget(b)
        if b["available_budget"] < amount:
            raise HTTPException(status_code=400, detail="Insufficient available budget for transfer")
        b["approved_budget"] = round(float(b.get("approved_budget", 0)) - amount, 2)
    elif txn_type == "RESERVE":
        b["reserved_budget"] = round(float(b.get("reserved_budget", 0)) + amount, 2)
    elif txn_type == "RELEASE_RESERVE":
        b["reserved_budget"] = max(0.0, round(float(b.get("reserved_budget", 0)) - amount, 2))
    elif txn_type == "COMMIT":
        b["committed_expenditure"] = round(float(b.get("committed_expenditure", 0)) + amount, 2)
    elif txn_type == "RELEASE_COMMIT":
        b["committed_expenditure"] = max(0.0, round(float(b.get("committed_expenditure", 0)) - amount, 2))
    elif txn_type == "ACTUAL_SPEND":
        b["actual_expenditure"] = round(float(b.get("actual_expenditure", 0)) + amount, 2)

    _recompute_budget(b)
    await db["budgets"].update_one(
        {"id": budget_id},
        {
            "$set": {
                "approved_budget": b["approved_budget"],
                "reserved_budget": b["reserved_budget"],
                "committed_expenditure": b["committed_expenditure"],
                "actual_expenditure": b["actual_expenditure"],
                "available_budget": b["available_budget"],
                "utilization_pct": b["utilization_pct"],
                "updated_at": utc_now_iso(),
            }
        },
    )

    txn_id = f"BTX-{uuid.uuid4().hex[:8].upper()}"
    txn_doc = {
        "id": txn_id,
        "timestamp": utc_now_iso(),
        "budget_id": budget_id,
        "budget_code": b["budget_code"],
        "budget_head_name": b["budget_head_name"],
        "department_name": b["department_name"],
        "txn_type": txn_type,
        "amount": round(amount, 2),
        "available_after": b["available_budget"],
        "reference_type": reference_type,
        "reference_id": reference_id,
        "notes": notes,
        "actor_id": actor["id"],
        "actor_name": actor["full_name"],
    }
    await db["budget_transactions"].insert_one(txn_doc)
    return txn_doc


@router.get("")
async def list_budgets(
    department_id: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    fiscal_year: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Department Head (HOD)", "Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if department_id:
        filt["department_id"] = department_id
    roles = set(get_effective_roles(current_user))
    if "Department Head (HOD)" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Finance Officer", "Procurement Officer"}):
        assigned = list(get_user_assigned_departments(current_user))
        if department_id and department_id not in assigned:
            raise HTTPException(status_code=403, detail="Budget is outside your assigned department scope")
        filt["department_id"] = {"$in": assigned} if assigned else "__none__"
    if category:
        filt["category"] = category
    if fiscal_year:
        filt["fiscal_year"] = fiscal_year
    docs = await db["budgets"].find(filt).sort("department_name", 1).to_list(200)
    for d in docs:
        d.pop("_id", None)
        _recompute_budget(d)
    return docs


@router.post("")
async def create_budget(
    payload: BudgetCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])),
):
    if payload.approved_budget < 0:
        raise HTTPException(status_code=400, detail="Budget cannot be negative")
    db = get_db()
    budget_code = await next_sequence_code("BUD", include_year=True, pad=4)
    doc = {
        "id": budget_code,
        "budget_code": budget_code,
        "fiscal_year": payload.fiscal_year,
        "department_id": payload.department_id,
        "department_name": payload.department_name,
        "category": payload.category,
        "budget_head_name": payload.budget_head_name,
        "approved_budget": round(payload.approved_budget, 2),
        "reserved_budget": 0.0,
        "committed_expenditure": 0.0,
        "actual_expenditure": 0.0,
        "available_budget": round(payload.approved_budget, 2),
        "utilization_pct": 0.0,
        "notes": payload.notes or "",
        "created_by": current_user["full_name"],
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    await db["budgets"].insert_one(doc)
    await post_budget_txn(budget_code, "ALLOCATE", 0.0, "Budget", budget_code, current_user, f"Initial allocation ₹{payload.approved_budget:,.2f}")
    await log_audit(current_user, "BUDGET_CREATED", "Budgets", "Budget", budget_code, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.get("/transactions")
async def list_budget_transactions(
    budget_id: Optional[str] = Query(None),
    limit: int = Query(150, le=500),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Department Head (HOD)", "Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if budget_id:
        filt["budget_id"] = budget_id
    roles = set(get_effective_roles(current_user))
    if "Department Head (HOD)" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Finance Officer", "Procurement Officer"}):
        assigned = get_user_assigned_departments(current_user)
        dept_budgets = await db["budgets"].find({"department_id": {"$in": list(assigned)}}).to_list(200) if assigned else []
        allowed_ids = [b["id"] for b in dept_budgets]
        if budget_id and budget_id not in allowed_ids:
            raise HTTPException(status_code=403, detail="Budget transactions are outside your assigned department scope")
        filt["budget_id"] = {"$in": allowed_ids} if allowed_ids else "__none__"
    docs = await db["budget_transactions"].find(filt).sort("timestamp", -1).limit(limit).to_list(limit)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/transfer")
async def transfer_budget(
    payload: BudgetTransferRequest,
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])),
):
    if payload.from_budget_id == payload.to_budget_id:
        raise HTTPException(status_code=400, detail="Source and destination budgets must differ")
    if payload.amount <= 0:
        raise HTTPException(status_code=400, detail="Transfer amount must be positive")
    trf_id = await next_sequence_code("BTR", include_year=True, pad=4)
    await post_budget_txn(
        payload.from_budget_id, "TRANSFER_OUT", payload.amount, "BudgetTransfer", trf_id, current_user,
        f"Transferred to {payload.to_budget_id}: {payload.reason}",
    )
    await post_budget_txn(
        payload.to_budget_id, "TRANSFER_IN", payload.amount, "BudgetTransfer", trf_id, current_user,
        f"Received from {payload.from_budget_id}: {payload.reason}",
    )
    await log_audit(
        current_user, "BUDGET_TRANSFERRED", "Budgets", "BudgetTransfer", trf_id,
        new_value={"from": payload.from_budget_id, "to": payload.to_budget_id, "amount": payload.amount},
        reason=payload.reason,
    )
    return {"transfer_id": trf_id, "message": "Budget transfer completed"}


@router.post("/exception-approval")
async def approve_budget_exception(
    payload: BudgetExceptionApproval,
    current_user: Dict[str, Any] = Depends(require_roles(["Principal", "Management/Admin", "System Administrator"])),
):
    if payload.additional_amount <= 0:
        raise HTTPException(status_code=400, detail="Additional budget exception amount must be positive")
    db = get_db()
    pr = await db["purchase_requisitions"].find_one({"id": payload.reference_pr_id})
    if pr:
        await enforce_segregation_of_duties(current_user, pr.get("created_by_id"), "approve budget exception", "PurchaseRequisition", payload.reference_pr_id)
    exc_id = await next_sequence_code("EXC", include_year=False, pad=4)
    await post_budget_txn(
        payload.budget_id, "EXCEPTION_INCREASE", payload.additional_amount,
        "Exception", exc_id, current_user,
        f"Budget exception for {payload.reference_pr_id}: {payload.justification}",
    )
    await db["exceptions"].insert_one({
        "id": exc_id,
        "exception_number": exc_id,
        "exception_type": "Budget-Override",
        "entity_type": "PurchaseRequisition",
        "entity_id": payload.reference_pr_id,
        "description": f"Supplementary budget allocation of {payload.additional_amount} on {payload.budget_id}",
        "justification": payload.justification,
        "financial_impact": payload.additional_amount,
        "status": "Approved",
        "requested_by_id": pr.get("created_by_id") if pr else current_user["id"],
        "requested_by_name": pr.get("created_by_name") if pr else current_user["full_name"],
        "approved_by": current_user["full_name"],
        "approved_by_id": current_user["id"],
        "approved_at": utc_now_iso(),
        "created_at": utc_now_iso(),
    })
    if pr:
        await db["purchase_requisitions"].update_one(
            {"id": payload.reference_pr_id},
            {"$set": {"budget_status": "Exception Approved", "budget_exception_id": exc_id}},
        )
    await log_audit(current_user, "BUDGET_EXCEPTION_APPROVED", "Budgets", "Exception", exc_id, new_value=payload.model_dump(), reason=payload.justification)
    return {"exception_id": exc_id, "message": "Budget exception approved and budget topped up"}
