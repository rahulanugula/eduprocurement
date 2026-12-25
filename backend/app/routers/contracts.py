import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, get_config_value, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import get_current_user, require_roles

router = APIRouter(prefix="/api/contracts", tags=["Contracts & AMC Management"])


class ContractCreate(BaseModel):
    title: str
    contract_type: str  # AMC, Security Services, Housekeeping, Pest Control, Internet Subscription, Software Subscription, Equipment Maintenance
    vendor_id: str
    start_date: str
    expiry_date: str
    contract_amount: float
    renewal_frequency: str = "Annual"
    payment_frequency: str = "Quarterly"
    notice_period_days: int = 30
    contract_owner_name: str
    department_name: str
    sla_terms: str
    auto_renew: bool = False
    licenses_purchased: Optional[int] = 0
    licenses_assigned: Optional[int] = 0
    licenses_active: Optional[int] = 0


class ContractServiceReceipt(BaseModel):
    period_label: str
    service_date: str
    sla_met: bool = True
    sla_score_pct: float = 100.0
    deduction_amount: float = 0.0
    remarks: str


class ContractVariationCreate(BaseModel):
    additional_amount: float
    new_expiry_date: Optional[str] = None
    reason: str


class ContractRenewalAction(BaseModel):
    action: str  # Renew, Extend, Re-Source, Close
    new_expiry_date: Optional[str] = None
    new_amount: Optional[float] = None
    remarks: str


def _enrich_contract_expiry(c: Dict[str, Any], lead_days: int = 60) -> Dict[str, Any]:
    c.pop("_id", None)
    try:
        exp = date.fromisoformat(str(c["expiry_date"])[:10])
        today = datetime.now(timezone.utc).date()
        days_left = (exp - today).days
    except Exception:
        days_left = 999
    c["days_to_expiry"] = days_left
    c["expiring_soon"] = (c.get("status") == "Active" and 0 <= days_left <= lead_days)
    c["is_expired"] = (c.get("status") == "Active" and days_left < 0)
    return c


@router.get("")
async def list_contracts(
    expiring_only: bool = Query(False),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Contract Manager", "Procurement Officer", "Finance Officer", "Asset Manager", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    alert_cfg = await get_config_value("alert_lead_days", {"contract_expiry_warning_days": 60})
    lead_days = int(alert_cfg.get("contract_expiry_warning_days", 60))
    docs = await db["contracts"].find({}).sort("expiry_date", 1).to_list(300)
    res = []
    for c in docs:
        _enrich_contract_expiry(c, lead_days)
        if expiring_only and not (c["expiring_soon"] or c["is_expired"]):
            continue
        res.append(c)
    return res


@router.post("")
async def create_contract(
    payload: ContractCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Contract Manager", "Procurement Officer", "Finance Officer", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    vendor = await db["vendors"].find_one({"id": payload.vendor_id})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    ctr_id = await next_sequence_code("CTR", include_year=True, pad=4)
    doc = {
        "id": ctr_id,
        "contract_number": ctr_id,
        "title": payload.title.strip(),
        "contract_type": payload.contract_type,
        "vendor_id": vendor["id"],
        "vendor_name": vendor["company_name"],
        "start_date": payload.start_date,
        "expiry_date": payload.expiry_date,
        "contract_amount": round(payload.contract_amount, 2),
        "billed_to_date": 0.0,
        "renewal_frequency": payload.renewal_frequency,
        "payment_frequency": payload.payment_frequency,
        "notice_period_days": payload.notice_period_days,
        "contract_owner_name": payload.contract_owner_name,
        "department_name": payload.department_name,
        "sla_terms": payload.sla_terms,
        "auto_renew": payload.auto_renew,
        "licenses_purchased": payload.licenses_purchased or 0,
        "licenses_assigned": payload.licenses_assigned or 0,
        "licenses_active": payload.licenses_active or 0,
        "status": "Active",
        "service_receipts": [],
        "variations": [],
        "renewal_history": [],
        "created_by_id": current_user["id"],
        "created_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
    }
    await db["contracts"].insert_one(doc)
    await log_audit(current_user, "CONTRACT_CREATED", "Contracts", "Contract", ctr_id, new_value=doc)
    return _enrich_contract_expiry(doc)


@router.post("/{ctr_id}/service-receipt")
async def record_service_receipt(
    ctr_id: str,
    payload: ContractServiceReceipt,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Contract Manager", "Department Head (HOD)", "Procurement Officer", "System Administrator", "Management/Admin"])
    ),
):
    db = get_db()
    c = await db["contracts"].find_one({"id": ctr_id})
    if not c:
        raise HTTPException(status_code=404, detail="Contract not found")
    srv_id = await next_sequence_code("SRV", include_year=True, pad=4)
    entry = {
        "service_receipt_id": srv_id,
        "period_label": payload.period_label,
        "service_date": payload.service_date,
        "sla_met": payload.sla_met,
        "sla_score_pct": payload.sla_score_pct,
        "deduction_amount": payload.deduction_amount,
        "remarks": payload.remarks,
        "recorded_by": current_user["full_name"],
        "recorded_at": utc_now_iso(),
    }
    await db["contracts"].update_one({"id": ctr_id}, {"$push": {"service_receipts": entry}})
    if not payload.sla_met:
        await create_notification(
            title=f"SLA Breach Logged: {ctr_id}",
            message=f"{c['title']} ({c['vendor_name']}) breached SLA during {payload.period_label}. Deduction ₹{payload.deduction_amount:,.2f}.",
            category="Contracts",
            severity="warning",
            target_roles=["Contract Manager", "Finance Officer", "Management/Admin"],
            entity_type="Contract",
            entity_id=ctr_id,
            action_url="/contracts",
        )
    await log_audit(current_user, "CONTRACT_SERVICE_RECEIPT", "Contracts", "Contract", ctr_id, new_value=entry)
    updated = await db["contracts"].find_one({"id": ctr_id})
    return _enrich_contract_expiry(updated)


@router.post("/{ctr_id}/variation")
async def add_contract_variation(
    ctr_id: str,
    payload: ContractVariationCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    c = await db["contracts"].find_one({"id": ctr_id})
    if not c:
        raise HTTPException(status_code=404, detail="Contract not found")
    new_amt = round(float(c["contract_amount"]) + payload.additional_amount, 2)
    var = {
        "variation_id": f"VAR-{uuid.uuid4().hex[:6].upper()}",
        "previous_amount": c["contract_amount"],
        "additional_amount": payload.additional_amount,
        "new_amount": new_amt,
        "new_expiry_date": payload.new_expiry_date or c["expiry_date"],
        "reason": payload.reason,
        "approved_by": current_user["full_name"],
        "approved_at": utc_now_iso(),
    }
    await db["contracts"].update_one(
        {"id": ctr_id},
        {
            "$set": {
                "contract_amount": new_amt,
                "expiry_date": payload.new_expiry_date or c["expiry_date"],
            },
            "$push": {"variations": var},
        },
    )
    await log_audit(current_user, "CONTRACT_VARIATION", "Contracts", "Contract", ctr_id, new_value=var, reason=payload.reason)
    updated = await db["contracts"].find_one({"id": ctr_id})
    return _enrich_contract_expiry(updated)


@router.put("/{ctr_id}/renewal")
async def process_contract_renewal(
    ctr_id: str,
    payload: ContractRenewalAction,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Contract Manager", "Principal", "Finance Officer", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    c = await db["contracts"].find_one({"id": ctr_id})
    if not c:
        raise HTTPException(status_code=404, detail="Contract not found")

    updates: Dict[str, Any] = {}
    if payload.action in ("Renew", "Extend"):
        if not payload.new_expiry_date:
            raise HTTPException(status_code=400, detail="New expiry date is required for renewal/extension")
        updates["expiry_date"] = payload.new_expiry_date
        if payload.new_amount is not None:
            updates["contract_amount"] = round(payload.new_amount, 2)
        updates["status"] = "Active"
    elif payload.action == "Re-Source":
        updates["status"] = "Pending Re-Sourcing"
    elif payload.action == "Close":
        updates["status"] = "Closed"
    else:
        raise HTTPException(status_code=400, detail="Action must be Renew, Extend, Re-Source, or Close")

    hist = {
        "action": payload.action,
        "previous_expiry": c["expiry_date"],
        "new_expiry": updates.get("expiry_date", c["expiry_date"]),
        "remarks": payload.remarks,
        "actor": current_user["full_name"],
        "timestamp": utc_now_iso(),
    }
    await db["contracts"].update_one({"id": ctr_id}, {"$set": updates, "$push": {"renewal_history": hist}})
    await log_audit(current_user, f"CONTRACT_{payload.action.upper()}", "Contracts", "Contract", ctr_id, new_value=hist, reason=payload.remarks)
    updated = await db["contracts"].find_one({"id": ctr_id})
    return _enrich_contract_expiry(updated)
