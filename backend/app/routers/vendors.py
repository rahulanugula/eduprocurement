import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import enforce_segregation_of_duties, get_current_user, get_effective_roles, require_roles

router = APIRouter(prefix="/api/vendors", tags=["Vendor Management"])

BANK_PRIVILEGED_ROLES = {"Finance Officer", "Principal", "Management/Admin", "System Administrator"}


class BankDetailsInput(BaseModel):
    account_name: str
    bank_name: str
    account_number: str
    ifsc_code: str
    branch: Optional[str] = ""


class VendorCreate(BaseModel):
    company_name: str
    contact_person: str
    email: str
    phone: str
    address: str
    gst_number: Optional[str] = ""
    pan_number: Optional[str] = ""
    categories: List[str]
    bank_details: BankDetailsInput
    documents: Optional[List[Dict[str, Any]]] = None
    notes: Optional[str] = ""


class VendorVerification(BaseModel):
    verification_status: str  # Verified, Rejected
    approval_status: str  # Approved, Conditional, Suspended, Blocked
    avl_listed: bool = True
    remarks: str


class BankChangeRequest(BaseModel):
    account_name: str
    bank_name: str
    account_number: str
    ifsc_code: str
    branch: Optional[str] = ""
    reason: str
    supporting_document: Optional[str] = ""


class BankChangeDecision(BaseModel):
    approved: bool
    remarks: str


class VendorComplaintCreate(BaseModel):
    category: str  # Delivery Delay, Quality Defect, Invoice Dispute, Conduct
    description: str
    reference_id: Optional[str] = ""
    severity: str = "Medium"


def _mask_vendor_bank(v: Dict[str, Any], user: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(v)
    out.pop("_id", None)
    roles = set(get_effective_roles(user))
    if not roles.intersection(BANK_PRIVILEGED_ROLES):
        bd = dict(out.get("bank_details") or {})
        acc = str(bd.get("account_number", ""))
        if len(acc) > 4:
            bd["account_number"] = "X" * (len(acc) - 4) + acc[-4:]
        bd["restricted_notice"] = "Full bank account masked (Finance/Admin only)"
        out["bank_details"] = bd
    return out


async def _detect_collusion(db: Any, phone: str, pan: str, gst: str, acc_no: str, exclude_id: str = "") -> List[str]:
    vendors = await db["vendors"].find({}).to_list(500)
    warnings = []
    for v in vendors:
        if v["id"] == exclude_id:
            continue
        if phone and v.get("phone", "").strip() == phone.strip():
            warnings.append(f"Shares phone number with {v['company_name']} ({v['id']})")
        if pan and v.get("pan_number", "").strip().upper() == pan.strip().upper():
            warnings.append(f"Shares PAN with {v['company_name']} ({v['id']})")
        if gst and v.get("gst_number", "").strip().upper() == gst.strip().upper():
            warnings.append(f"Shares GSTIN with {v['company_name']} ({v['id']})")
        v_acc = (v.get("bank_details") or {}).get("account_number", "")
        if acc_no and v_acc and v_acc.strip() == acc_no.strip():
            warnings.append(f"Shares Bank Account with {v['company_name']} ({v['id']})")
    return warnings


@router.get("")
async def list_vendors(
    category: Optional[str] = Query(None),
    avl_only: bool = Query(False),
    status: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    docs = await db["vendors"].find({}).sort("company_name", 1).to_list(300)
    result = []
    for v in docs:
        if category and category not in (v.get("categories") or []):
            continue
        if avl_only and (not v.get("avl_listed") or v.get("approval_status") not in ("Approved", "Conditional")):
            continue
        if status and v.get("approval_status") != status:
            continue
        result.append(_mask_vendor_bank(v, current_user))
    return result


@router.get("/{vendor_id}")
async def get_vendor(
    vendor_id: str,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    v = await db["vendors"].find_one({"id": vendor_id})
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found")
    return _mask_vendor_bank(v, current_user)


@router.post("")
async def register_vendor(
    payload: VendorCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Finance Officer", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    collusion_flags = await _detect_collusion(
        db, payload.phone, payload.pan_number or "", payload.gst_number or "", payload.bank_details.account_number
    )
    ven_id = await next_sequence_code("VEN", include_year=False, pad=5)
    doc = {
        "id": ven_id,
        "vendor_code": ven_id,
        "company_name": payload.company_name.strip(),
        "contact_person": payload.contact_person.strip(),
        "email": payload.email.strip().lower(),
        "phone": payload.phone.strip(),
        "address": payload.address.strip(),
        "gst_number": (payload.gst_number or "").strip().upper(),
        "pan_number": (payload.pan_number or "").strip().upper(),
        "categories": payload.categories,
        "bank_details": payload.bank_details.model_dump(),
        "bank_history": [],
        "pending_bank_change": None,
        "documents": payload.documents or [],
        "verification_status": "Pending",
        "approval_status": "Potential",
        "avl_listed": False,
        "collusion_flags": collusion_flags,
        "performance_metrics": {
            "total_orders": 0,
            "on_time_delivery_pct": 100.0,
            "quality_acceptance_pct": 100.0,
            "invoice_accuracy_pct": 100.0,
            "rating": 4.0,
            "complaints_count": 0,
        },
        "complaints": [],
        "notes": payload.notes or "",
        "onboarded_by_id": current_user["id"],
        "onboarded_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    await db["vendors"].insert_one(doc)
    await log_audit(current_user, "VENDOR_REGISTERED", "Vendors", "Vendor", ven_id, new_value={"company": payload.company_name, "collusion_flags": collusion_flags})
    await create_notification(
        title=f"New Vendor Onboarding Verification: {payload.company_name}",
        message=f"{ven_id} submitted for document/bank verification." + (" COLLUSION WARNING detected!" if collusion_flags else ""),
        category="Vendors",
        severity="urgent" if collusion_flags else "info",
        target_roles=["Finance Officer", "Principal", "Management/Admin"],
        entity_type="Vendor",
        entity_id=ven_id,
        action_url="/vendors",
    )
    return _mask_vendor_bank(doc, current_user)


@router.put("/{vendor_id}/verify")
async def verify_and_approve_vendor(
    vendor_id: str,
    payload: VendorVerification,
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])),
):
    db = get_db()
    v = await db["vendors"].find_one({"id": vendor_id})
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found")
    await enforce_segregation_of_duties(current_user, v.get("onboarded_by_id"), "verify/approve", "Vendor", vendor_id)

    await db["vendors"].update_one(
        {"id": vendor_id},
        {
            "$set": {
                "verification_status": payload.verification_status,
                "approval_status": payload.approval_status,
                "avl_listed": payload.avl_listed and payload.approval_status in ("Approved", "Conditional"),
                "verified_by": current_user["full_name"],
                "verified_at": utc_now_iso(),
                "verification_remarks": payload.remarks,
                "updated_at": utc_now_iso(),
            }
        },
    )
    await log_audit(
        current_user, "VENDOR_VERIFIED", "Vendors", "Vendor", vendor_id,
        previous_value=v.get("approval_status"), new_value=payload.approval_status, reason=payload.remarks,
    )
    updated = await db["vendors"].find_one({"id": vendor_id})
    return _mask_vendor_bank(updated, current_user)


@router.post("/{vendor_id}/bank-change")
async def request_bank_change(
    vendor_id: str,
    payload: BankChangeRequest,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Finance Officer", "Contract Manager", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    v = await db["vendors"].find_one({"id": vendor_id})
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found")
    req_id = f"BNK-{uuid.uuid4().hex[:8].upper()}"
    pending = {
        "request_id": req_id,
        "new_bank_details": {
            "account_name": payload.account_name,
            "bank_name": payload.bank_name,
            "account_number": payload.account_number,
            "ifsc_code": payload.ifsc_code,
            "branch": payload.branch or "",
        },
        "reason": payload.reason,
        "supporting_document": payload.supporting_document or "",
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user["full_name"],
        "requested_at": utc_now_iso(),
        "status": "Pending Enhanced Verification",
    }
    await db["vendors"].update_one(
        {"id": vendor_id},
        {"$set": {"pending_bank_change": pending, "updated_at": utc_now_iso()}},
    )
    await log_audit(current_user, "VENDOR_BANK_CHANGE_REQUESTED", "Vendors", "Vendor", vendor_id, new_value={"request_id": req_id}, reason=payload.reason)
    await create_notification(
        title=f"High-Risk Vendor Bank Change: {v['company_name']}",
        message=f"Enhanced maker-checker verification required before modifying bank account for {vendor_id}.",
        category="Security",
        severity="urgent",
        target_roles=["Finance Officer", "Principal", "Management/Admin"],
        entity_type="Vendor",
        entity_id=vendor_id,
        action_url="/vendors",
    )
    updated = await db["vendors"].find_one({"id": vendor_id})
    return _mask_vendor_bank(updated, current_user)


@router.put("/{vendor_id}/bank-change/verify")
async def verify_bank_change(
    vendor_id: str,
    payload: BankChangeDecision,
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])),
):
    db = get_db()
    v = await db["vendors"].find_one({"id": vendor_id})
    if not v or not v.get("pending_bank_change"):
        raise HTTPException(status_code=404, detail="No pending bank change request for this vendor")
    pending = v["pending_bank_change"]
    await enforce_segregation_of_duties(current_user, pending["requested_by_id"], "verify bank change", "Vendor", vendor_id)

    if payload.approved:
        old_bank = dict(v.get("bank_details") or {})
        old_bank["archived_at"] = utc_now_iso()
        old_bank["replaced_reason"] = pending["reason"]
        await db["vendors"].update_one(
            {"id": vendor_id},
            {
                "$set": {
                    "bank_details": pending["new_bank_details"],
                    "pending_bank_change": None,
                    "updated_at": utc_now_iso(),
                },
                "$push": {"bank_history": old_bank},
            },
        )
        await log_audit(
            current_user, "VENDOR_BANK_CHANGE_APPROVED", "Vendors", "Vendor", vendor_id,
            previous_value={"bank": old_bank.get("bank_name")},
            new_value={"bank": pending["new_bank_details"]["bank_name"]},
            reason=payload.remarks,
        )
    else:
        await db["vendors"].update_one(
            {"id": vendor_id},
            {"$set": {"pending_bank_change": None, "updated_at": utc_now_iso()}},
        )
        await log_audit(current_user, "VENDOR_BANK_CHANGE_REJECTED", "Vendors", "Vendor", vendor_id, reason=payload.remarks)

    updated = await db["vendors"].find_one({"id": vendor_id})
    return _mask_vendor_bank(updated, current_user)


@router.post("/{vendor_id}/complaints")
async def add_vendor_complaint(
    vendor_id: str,
    payload: VendorComplaintCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Store Manager", "Procurement Officer", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    v = await db["vendors"].find_one({"id": vendor_id})
    if not v:
        raise HTTPException(status_code=404, detail="Vendor not found")
    comp = {
        "id": f"CMP-{uuid.uuid4().hex[:6].upper()}",
        "category": payload.category,
        "description": payload.description,
        "reference_id": payload.reference_id or "",
        "severity": payload.severity,
        "logged_by": current_user["full_name"],
        "logged_at": utc_now_iso(),
    }
    perf = dict(v.get("performance_metrics") or {})
    perf["complaints_count"] = int(perf.get("complaints_count", 0)) + 1
    perf["rating"] = max(1.0, round(float(perf.get("rating", 4.0)) - (0.3 if payload.severity == "High" else 0.15), 1))
    await db["vendors"].update_one(
        {"id": vendor_id},
        {"$push": {"complaints": comp}, "$set": {"performance_metrics": perf, "updated_at": utc_now_iso()}},
    )
    await log_audit(current_user, "VENDOR_COMPLAINT_LOGGED", "Vendors", "Vendor", vendor_id, new_value=comp)
    updated = await db["vendors"].find_one({"id": vendor_id})
    return _mask_vendor_bank(updated, current_user)
