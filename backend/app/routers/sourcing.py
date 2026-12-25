import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.audit import create_notification, get_config_value, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import (
    check_conflict_of_interest,
    enforce_segregation_of_duties,
    get_current_user,
    require_phase1_pr_enabled,
    require_roles,
)

router = APIRouter(prefix="/api/sourcing", tags=["RFQs, Quotations & Comparative Statement"])


class RFQCreate(BaseModel):
    pr_ids: List[str]
    title: str
    rfq_type: str = "Formal RFQ"  # Simple Enquiry, Formal RFQ
    invited_vendor_ids: List[str]
    submission_deadline: str
    delivery_location: str = "Prakriti School Central Store"
    payment_terms_expected: str = "Net 30 days after GRN & Invoice Verification"
    technical_specs: Optional[List[Dict[str, Any]]] = None  # [{spec, requirement_type: Mandatory|Desirable}]
    terms_and_conditions: Optional[str] = ""


class ClarificationCreate(BaseModel):
    question_or_amendment: str
    response_text: str


class QuotationLineInput(BaseModel):
    item_name: str
    quantity: float
    unit_price: float
    tax_pct: float = 18.0
    remarks: Optional[str] = ""


class QuotationCreate(BaseModel):
    rfq_id: str
    vendor_id: str
    quotation_date: str
    valid_until: str
    quote_stage: str = "Initial"  # Initial, Revised, BAFO
    items: List[QuotationLineInput]
    freight_charges: float = 0.0
    installation_charges: float = 0.0
    other_charges: float = 0.0
    delivery_days: int
    warranty_terms: str
    payment_terms: str
    notes: Optional[str] = ""
    attachments: Optional[List[Dict[str, Any]]] = None


class TechEvaluationInput(BaseModel):
    is_technically_compliant: bool
    compliance_score: float = 100.0
    spec_checklist: Optional[List[Dict[str, Any]]] = None
    remarks: str


class NegotiationEntry(BaseModel):
    negotiated_amount: float
    summary: str


class VendorSelectionProposal(BaseModel):
    selected_quotation_id: str
    selection_justification: str
    fewer_quotes_justification: Optional[str] = ""


class SelectionApproval(BaseModel):
    approved: bool
    remarks: str


@router.get("/rfqs")
async def list_rfqs(
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Technical Evaluator", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    docs = await db["rfqs"].find({}).sort("created_at", -1).to_list(300)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.get("/rfqs/{rfq_id}")
async def get_rfq(
    rfq_id: str,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Technical Evaluator", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    doc = await db["rfqs"].find_one({"id": rfq_id})
    if not doc:
        raise HTTPException(status_code=404, detail="RFQ not found")
    doc.pop("_id", None)
    return doc


@router.post("/rfqs")
async def create_rfq(
    payload: RFQCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Management/Admin", "System Administrator"])
    ),
):
    require_phase1_pr_enabled()
    if not payload.pr_ids or not payload.invited_vendor_ids:
        raise HTTPException(status_code=400, detail="Select at least one approved PR and one vendor")

    db = get_db()
    prs = []
    consolidated_items: List[Dict[str, Any]] = []
    department_names = set()
    for pid in payload.pr_ids:
        pr = await db["purchase_requisitions"].find_one({"id": pid})
        if not pr:
            raise HTTPException(status_code=404, detail=f"PR {pid} not found")
        if pr["status"] not in ("Approved", "RFQ Created"):
            raise HTTPException(status_code=400, detail=f"PR {pid} must be Approved before creating RFQ")
        prs.append(pr)
        department_names.add(pr["department_name"])
        for line in pr.get("items", []):
            consolidated_items.append({**line, "pr_id": pid})

    invited_vendors = []
    for vid in payload.invited_vendor_ids:
        v = await db["vendors"].find_one({"id": vid})
        if not v:
            raise HTTPException(status_code=404, detail=f"Vendor {vid} not found")
        if v.get("approval_status") in ("Suspended", "Blocked", "Inactive"):
            raise HTTPException(status_code=400, detail=f"Cannot invite {v['company_name']} — status is {v['approval_status']}")
        invited_vendors.append({"vendor_id": vid, "company_name": v["company_name"], "email": v["email"]})

    rfq_id = await next_sequence_code("RFQ", include_year=True, pad=5)
    doc = {
        "id": rfq_id,
        "rfq_number": rfq_id,
        "title": payload.title.strip(),
        "rfq_type": payload.rfq_type,
        "pr_ids": payload.pr_ids,
        "departments": sorted(department_names),
        "items": consolidated_items,
        "invited_vendors": invited_vendors,
        "submission_deadline": payload.submission_deadline,
        "delivery_location": payload.delivery_location,
        "payment_terms_expected": payload.payment_terms_expected,
        "technical_specs": payload.technical_specs or [],
        "terms_and_conditions": payload.terms_and_conditions or "",
        "clarifications": [],
        "status": "Open",
        "selected_quotation_id": None,
        "selected_vendor_id": None,
        "selected_vendor_name": None,
        "selection_justification": "",
        "selection_status": "Pending",
        "created_by_id": current_user["id"],
        "created_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "updated_at": utc_now_iso(),
    }
    await db["rfqs"].insert_one(doc)
    for pid in payload.pr_ids:
        await db["purchase_requisitions"].update_one(
            {"id": pid},
            {"$set": {"status": "RFQ Created", "updated_at": utc_now_iso()}, "$addToSet": {"rfq_ids": rfq_id}},
        )

    await log_audit(current_user, "RFQ_CREATED", "Sourcing", "RFQ", rfq_id, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.post("/rfqs/{rfq_id}/clarify")
async def add_rfq_clarification(
    rfq_id: str,
    payload: ClarificationCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Technical Evaluator", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    rfq = await db["rfqs"].find_one({"id": rfq_id})
    if not rfq:
        raise HTTPException(status_code=404, detail="RFQ not found")
    entry = {
        "id": f"CLR-{uuid.uuid4().hex[:6].upper()}",
        "question_or_amendment": payload.question_or_amendment,
        "response_text": payload.response_text,
        "issued_to_all_invited_vendors": True,
        "issued_by": current_user["full_name"],
        "issued_at": utc_now_iso(),
    }
    await db["rfqs"].update_one(
        {"id": rfq_id},
        {"$push": {"clarifications": entry}, "$set": {"updated_at": utc_now_iso()}},
    )
    await log_audit(current_user, "RFQ_CLARIFICATION_ISSUED", "Sourcing", "RFQ", rfq_id, new_value=entry)
    return entry


@router.get("/quotations")
async def list_quotations(
    rfq_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Technical Evaluator", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt = {"rfq_id": rfq_id} if rfq_id else {}
    docs = await db["quotations"].find(filt).sort("created_at", -1).to_list(300)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/quotations")
async def submit_quotation(
    payload: QuotationCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    rfq = await db["rfqs"].find_one({"id": payload.rfq_id})
    if not rfq:
        raise HTTPException(status_code=404, detail="RFQ not found")
    vendor = await db["vendors"].find_one({"id": payload.vendor_id})
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    # Preserve prior versions — NEVER overwrite!
    prior_quotes = await db["quotations"].find({"rfq_id": payload.rfq_id, "vendor_id": payload.vendor_id}).to_list(20)
    version = len(prior_quotes) + 1
    for pq in prior_quotes:
        await db["quotations"].update_one({"id": pq["id"]}, {"$set": {"is_latest": False, "status": "Superseded"}})

    subtotal = 0.0
    tax_total = 0.0
    lines = []
    for ln in payload.items:
        base = round(ln.quantity * ln.unit_price, 2)
        tax_amt = round(base * ln.tax_pct / 100.0, 2)
        subtotal = round(subtotal + base, 2)
        tax_total = round(tax_total + tax_amt, 2)
        lines.append({
            "item_name": ln.item_name,
            "quantity": ln.quantity,
            "unit_price": ln.unit_price,
            "tax_pct": ln.tax_pct,
            "base_amount": base,
            "tax_amount": tax_amt,
            "line_total": round(base + tax_amt, 2),
            "remarks": ln.remarks or "",
        })

    landed_cost = round(subtotal + tax_total + payload.freight_charges + payload.installation_charges + payload.other_charges, 2)
    quo_id = await next_sequence_code("QUO", include_year=True, pad=5)
    doc = {
        "id": quo_id,
        "quotation_number": quo_id,
        "rfq_id": payload.rfq_id,
        "vendor_id": payload.vendor_id,
        "vendor_name": vendor["company_name"],
        "version": version,
        "quote_stage": payload.quote_stage if version == 1 else (payload.quote_stage or f"Revised V{version}"),
        "is_latest": True,
        "quotation_date": payload.quotation_date,
        "valid_until": payload.valid_until,
        "items": lines,
        "subtotal_amount": subtotal,
        "tax_amount": tax_total,
        "freight_charges": payload.freight_charges,
        "installation_charges": payload.installation_charges,
        "other_charges": payload.other_charges,
        "total_landed_cost": landed_cost,
        "delivery_days": payload.delivery_days,
        "warranty_terms": payload.warranty_terms,
        "payment_terms": payload.payment_terms,
        "notes": payload.notes or "",
        "attachments": payload.attachments or [],
        "technical_compliance": None,
        "is_technically_compliant": None,
        "negotiation_history": [],
        "status": "Submitted",
        "recorded_by": current_user["full_name"],
        "created_at": utc_now_iso(),
    }
    await db["quotations"].insert_one(doc)
    await log_audit(current_user, "QUOTATION_RECORDED", "Sourcing", "Quotation", quo_id, new_value={"rfq": payload.rfq_id, "vendor": vendor["company_name"], "version": version, "landed": landed_cost})
    doc.pop("_id", None)
    return doc


@router.put("/quotations/{quo_id}/technical-evaluation")
async def evaluate_technical_compliance(
    quo_id: str,
    payload: TechEvaluationInput,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Technical Evaluator", "Department Head (HOD)", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    q = await db["quotations"].find_one({"id": quo_id})
    if not q:
        raise HTTPException(status_code=404, detail="Quotation not found")
    await check_conflict_of_interest(current_user, q["vendor_id"], f"Quotation {quo_id}")

    tech = {
        "is_technically_compliant": payload.is_technically_compliant,
        "compliance_score": payload.compliance_score,
        "spec_checklist": payload.spec_checklist or [],
        "remarks": payload.remarks,
        "evaluated_by": current_user["full_name"],
        "evaluated_by_id": current_user["id"],
        "evaluated_at": utc_now_iso(),
    }
    await db["quotations"].update_one(
        {"id": quo_id},
        {"$set": {"technical_compliance": tech, "is_technically_compliant": payload.is_technically_compliant}},
    )
    await log_audit(current_user, "TECH_EVALUATION_RECORDED", "Sourcing", "Quotation", quo_id, new_value=tech)
    updated = await db["quotations"].find_one({"id": quo_id})
    updated.pop("_id", None)
    return updated


@router.post("/quotations/{quo_id}/negotiate")
async def log_negotiation(
    quo_id: str,
    payload: NegotiationEntry,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    q = await db["quotations"].find_one({"id": quo_id})
    if not q:
        raise HTTPException(status_code=404, detail="Quotation not found")
    prev_amt = float(q["total_landed_cost"])
    entry = {
        "previous_amount": prev_amt,
        "negotiated_amount": payload.negotiated_amount,
        "savings": round(prev_amt - payload.negotiated_amount, 2),
        "summary": payload.summary,
        "logged_by": current_user["full_name"],
        "logged_at": utc_now_iso(),
    }
    await db["quotations"].update_one(
        {"id": quo_id},
        {
            "$set": {"total_landed_cost": payload.negotiated_amount},
            "$push": {"negotiation_history": entry},
        },
    )
    await log_audit(current_user, "QUOTATION_NEGOTIATED", "Sourcing", "Quotation", quo_id, previous_value=prev_amt, new_value=payload.negotiated_amount, reason=payload.summary)
    updated = await db["quotations"].find_one({"id": quo_id})
    updated.pop("_id", None)
    return updated


@router.get("/rfqs/{rfq_id}/comparative-statement")
async def get_comparative_statement(
    rfq_id: str,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Technical Evaluator", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    rfq = await db["rfqs"].find_one({"id": rfq_id})
    if not rfq:
        raise HTTPException(status_code=404, detail="RFQ not found")

    quotes = await db["quotations"].find({"rfq_id": rfq_id, "is_latest": True}).to_list(50)
    all_versions = await db["quotations"].find({"rfq_id": rfq_id}).sort("version", 1).to_list(100)
    for q in quotes:
        q.pop("_id", None)
    for av in all_versions:
        av.pop("_id", None)

    thresholds = await get_config_value("procurement_thresholds", {"min_quotes_formal": 3})
    min_quotes = int(thresholds.get("min_quotes_formal", 3))

    eligible = [q for q in quotes if q.get("is_technically_compliant") is not False]
    lowest_q = min(eligible, key=lambda x: float(x["total_landed_cost"])) if eligible else None

    for q in quotes:
        q["is_lowest_l1"] = bool(lowest_q and q["id"] == lowest_q["id"])

    rfq.pop("_id", None)
    return {
        "rfq": rfq,
        "latest_quotations": quotes,
        "all_quotation_versions": all_versions,
        "lowest_l1_quotation_id": lowest_q["id"] if lowest_q else None,
        "lowest_l1_vendor_name": lowest_q["vendor_name"] if lowest_q else None,
        "quotes_received_count": len(quotes),
        "minimum_quotes_required": min_quotes,
        "fewer_quotes_flag": len(quotes) < min_quotes,
    }


@router.post("/rfqs/{rfq_id}/select-vendor")
async def propose_vendor_selection(
    rfq_id: str,
    payload: VendorSelectionProposal,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Procurement Officer", "Contract Manager", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    rfq = await db["rfqs"].find_one({"id": rfq_id})
    if not rfq:
        raise HTTPException(status_code=404, detail="RFQ not found")
    chosen = await db["quotations"].find_one({"id": payload.selected_quotation_id, "rfq_id": rfq_id})
    if not chosen:
        raise HTTPException(status_code=404, detail="Quotation not found for this RFQ")
    if chosen.get("is_technically_compliant") is False:
        raise HTTPException(status_code=400, detail="Cannot select a technically non-compliant quotation")

    await check_conflict_of_interest(current_user, chosen["vendor_id"], f"RFQ {rfq_id} vendor selection")

    latest_quotes = await db["quotations"].find({"rfq_id": rfq_id, "is_latest": True}).to_list(50)
    eligible = [q for q in latest_quotes if q.get("is_technically_compliant") is not False]
    lowest = min(eligible, key=lambda x: float(x["total_landed_cost"])) if eligible else chosen
    is_non_l1 = chosen["id"] != lowest["id"]

    thresholds = await get_config_value("procurement_thresholds", {"min_quotes_formal": 3})
    min_quotes = int(thresholds.get("min_quotes_formal", 3))
    fewer_quotes = len(latest_quotes) < min_quotes

    if is_non_l1 and len(payload.selection_justification.strip()) < 10:
        raise HTTPException(status_code=400, detail="Detailed commercial/technical justification is mandatory when not selecting L1 lowest quote.")
    if fewer_quotes and not (payload.fewer_quotes_justification or "").strip():
        raise HTTPException(
            status_code=400,
            detail=f"Only {len(latest_quotes)} quotation(s) received (policy requires {min_quotes}). Provide a Fewer-Quotations justification.",
        )

    if fewer_quotes or is_non_l1:
        exc_id = await next_sequence_code("EXC", include_year=False, pad=4)
        await db["exceptions"].insert_one({
            "id": exc_id,
            "exception_number": exc_id,
            "exception_type": "Fewer-Quotations" if fewer_quotes else "Non-L1-Selection",
            "entity_type": "RFQ",
            "entity_id": rfq_id,
            "description": f"Selected {chosen['vendor_name']} on {rfq_id} ({len(latest_quotes)} quotes, L1={lowest['vendor_name']})",
            "justification": payload.fewer_quotes_justification or payload.selection_justification,
            "financial_impact": round(float(chosen["total_landed_cost"]) - float(lowest["total_landed_cost"]), 2),
            "status": "Pending Approval",
            "requested_by_id": current_user["id"],
            "requested_by_name": current_user["full_name"],
            "created_at": utc_now_iso(),
        })

    await db["rfqs"].update_one(
        {"id": rfq_id},
        {
            "$set": {
                "status": "Selection Pending Approval",
                "selected_quotation_id": chosen["id"],
                "selected_vendor_id": chosen["vendor_id"],
                "selected_vendor_name": chosen["vendor_name"],
                "selected_amount": chosen["total_landed_cost"],
                "is_non_l1_selection": is_non_l1,
                "fewer_quotes_flag": fewer_quotes,
                "fewer_quotes_justification": payload.fewer_quotes_justification or "",
                "selection_justification": payload.selection_justification,
                "selection_proposed_by_id": current_user["id"],
                "selection_proposed_by_name": current_user["full_name"],
                "selection_status": "Pending Approval",
                "updated_at": utc_now_iso(),
            }
        },
    )
    await log_audit(
        current_user, "VENDOR_SELECTION_PROPOSED", "Sourcing", "RFQ", rfq_id,
        new_value={"vendor": chosen["vendor_name"], "amount": chosen["total_landed_cost"], "non_l1": is_non_l1},
        reason=payload.selection_justification,
    )
    await create_notification(
        title=f"Vendor Selection Approval Required: {rfq_id}",
        message=f"Selected {chosen['vendor_name']} (₹{chosen['total_landed_cost']:,.2f}) for '{rfq['title']}'.",
        category="Procurement",
        severity="warning" if (is_non_l1 or fewer_quotes) else "info",
        target_roles=["Finance Officer", "Principal", "Management/Admin"],
        entity_type="RFQ",
        entity_id=rfq_id,
        action_url="/sourcing",
    )
    updated = await db["rfqs"].find_one({"id": rfq_id})
    updated.pop("_id", None)
    return updated


@router.put("/rfqs/{rfq_id}/approve-selection")
async def approve_vendor_selection(
    rfq_id: str,
    payload: SelectionApproval,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    rfq = await db["rfqs"].find_one({"id": rfq_id})
    if not rfq:
        raise HTTPException(status_code=404, detail="RFQ not found")
    if rfq.get("selection_status") != "Pending Approval":
        raise HTTPException(status_code=400, detail="RFQ selection is not pending approval")

    await enforce_segregation_of_duties(current_user, rfq.get("selection_proposed_by_id"), "approve vendor selection", "RFQ", rfq_id)
    await check_conflict_of_interest(current_user, rfq.get("selected_vendor_id"), f"RFQ {rfq_id} selection approval")

    new_sel_status = "Approved" if payload.approved else "Rejected"
    new_rfq_status = "Awarded" if payload.approved else "Comparative Statement Ready"
    await db["rfqs"].update_one(
        {"id": rfq_id},
        {
            "$set": {
                "status": new_rfq_status,
                "selection_status": new_sel_status,
                "selection_approved_by": current_user["full_name"],
                "selection_approved_at": utc_now_iso(),
                "selection_approval_remarks": payload.remarks,
                "updated_at": utc_now_iso(),
            }
        },
    )
    await log_audit(
        current_user, f"VENDOR_SELECTION_{new_sel_status.upper()}", "Sourcing", "RFQ", rfq_id,
        previous_value="Pending Approval", new_value=new_sel_status, reason=payload.remarks,
    )
    if payload.approved:
        await create_notification(
            title=f"Vendor Selection Approved: {rfq_id}",
            message=f"{rfq['selected_vendor_name']} approved for '{rfq['title']}'. Ready to generate Purchase Order.",
            category="Procurement",
            severity="info",
            target_roles=["Procurement Officer"],
            entity_type="RFQ",
            entity_id=rfq_id,
            action_url="/purchase-orders",
        )
    updated = await db["rfqs"].find_one({"id": rfq_id})
    updated.pop("_id", None)
    return updated
