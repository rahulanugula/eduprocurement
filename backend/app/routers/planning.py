from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import get_current_user, require_roles

router = APIRouter(prefix="/api/planning", tags=["Annual Procurement Planning"])


class AnnualPlanCreate(BaseModel):
    fiscal_year: str = "FY 2026-27"
    department_id: str
    department_name: str
    item_name: str
    category: str
    item_type: str = "Consumable"
    demand_type: str = "New"  # New, Replacement, Replenishment
    planned_quantity: float
    unit_of_measurement: str = "Nos"
    estimated_unit_cost: float
    target_quarter: str = "Q2 (Jul-Sep)"
    planned_procurement_month: str = "2026-07"
    budget_id: Optional[str] = ""
    justification: str


class PlanReview(BaseModel):
    decision: str  # Approve Baseline, Defer, Reject
    remarks: str


@router.get("")
async def list_annual_plans(
    fiscal_year: Optional[str] = Query(None),
    department_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Department Head (HOD)", "Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if fiscal_year:
        filt["fiscal_year"] = fiscal_year
    if department_id:
        filt["department_id"] = department_id
    docs = await db["annual_plans"].find(filt).sort("created_at", -1).to_list(500)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("")
async def create_annual_plan(
    payload: AnnualPlanCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Department Head (HOD)", "Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    app_id = await next_sequence_code("APP", include_year=True, pad=4)
    total_est = round(payload.planned_quantity * payload.estimated_unit_cost, 2)
    doc = {
        "id": app_id,
        "plan_code": app_id,
        "fiscal_year": payload.fiscal_year,
        "department_id": payload.department_id,
        "department_name": payload.department_name,
        "item_name": payload.item_name.strip(),
        "category": payload.category,
        "item_type": payload.item_type,
        "demand_type": payload.demand_type,
        "planned_quantity": payload.planned_quantity,
        "unit_of_measurement": payload.unit_of_measurement,
        "estimated_unit_cost": payload.estimated_unit_cost,
        "estimated_total_cost": total_est,
        "target_quarter": payload.target_quarter,
        "planned_procurement_month": payload.planned_procurement_month,
        "budget_id": payload.budget_id or "",
        "justification": payload.justification,
        "status": "Submitted for Plan Review",
        "authorizes_purchase_automatically": False,  # Blueprint rule!
        "created_by_id": current_user["id"],
        "created_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
    }
    await db["annual_plans"].insert_one(doc)
    await log_audit(current_user, "APP_ITEM_SUBMITTED", "Planning", "AnnualPlan", app_id, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.put("/{app_id}/review")
async def review_annual_plan(
    app_id: str,
    payload: PlanReview,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    plan = await db["annual_plans"].find_one({"id": app_id})
    if not plan:
        raise HTTPException(status_code=404, detail="Annual plan item not found")
    status_map = {
        "Approve Baseline": "Approved Baseline",
        "Defer": "Deferred",
        "Reject": "Rejected",
    }
    if payload.decision not in status_map:
        raise HTTPException(status_code=400, detail="Invalid decision")
    new_status = status_map[payload.decision]
    await db["annual_plans"].update_one(
        {"id": app_id},
        {
            "$set": {
                "status": new_status,
                "reviewed_by": current_user["full_name"],
                "reviewed_at": utc_now_iso(),
                "review_remarks": payload.remarks,
            }
        },
    )
    await log_audit(current_user, "APP_REVIEWED", "Planning", "AnnualPlan", app_id, previous_value=plan["status"], new_value=new_status, reason=payload.remarks)
    updated = await db["annual_plans"].find_one({"id": app_id})
    updated.pop("_id", None)
    return updated


@router.get("/consolidation")
async def get_demand_consolidation(
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    plans = await db["annual_plans"].find({"status": "Approved Baseline"}).to_list(500)
    by_category: Dict[str, Dict[str, Any]] = {}
    for p in plans:
        cat = p["category"]
        if cat not in by_category:
            by_category[cat] = {"category": cat, "total_items": 0, "total_qty": 0.0, "total_estimated_cost": 0.0, "departments": set()}
        by_category[cat]["total_items"] += 1
        by_category[cat]["total_qty"] += float(p.get("planned_quantity", 0))
        by_category[cat]["total_estimated_cost"] += float(p.get("estimated_total_cost", 0))
        by_category[cat]["departments"].add(p["department_name"])

    return [
        {
            "category": k,
            "total_items": v["total_items"],
            "total_qty": round(v["total_qty"], 2),
            "total_estimated_cost": round(v["total_estimated_cost"], 2),
            "departments": sorted(v["departments"]),
        }
        for k, v in by_category.items()
    ]
