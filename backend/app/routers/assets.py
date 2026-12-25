import io
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
import qrcode

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import enforce_segregation_of_duties, get_current_user, require_roles

router = APIRouter(prefix="/api/assets", tags=["Fixed Asset Management"])


class AssetCreate(BaseModel):
    asset_name: str
    category: str = "IT Hardware"
    category_code: str = "IT"
    po_id: Optional[str] = ""
    grn_id: Optional[str] = ""
    vendor_id: Optional[str] = ""
    vendor_name: Optional[str] = ""
    serial_number: str
    purchase_date: str
    purchase_cost: float
    warranty_expiry_date: Optional[str] = ""
    location: str
    department_name: str
    custodian_type: str = "Department"  # Individual, Department, Location
    custodian_name: str
    notes: Optional[str] = ""


class AssetTransferInput(BaseModel):
    new_location: str
    new_department: str
    new_custodian_name: str
    new_custodian_type: str = "Department"
    reason: str


class MaintenanceCreate(BaseModel):
    maintenance_type: str = "Preventive"  # Preventive, Corrective, Calibration
    issue_description: str
    vendor_name: Optional[str] = ""
    estimated_cost: float = 0.0
    is_chargeable: bool = False
    warranty_or_amc_checked: bool = True
    performed_date: str
    remarks: Optional[str] = ""


class AssetVerifyInput(BaseModel):
    condition: str = "Good"  # Good, Fair, Needs Repair, Missing
    location_confirmed: str
    remarks: str


class AssetDisposalRequest(BaseModel):
    disposal_method: str  # E-Waste Recycle, Auction/Sale, Scrap, Donation
    reason: str
    data_sanitization_completed: bool = True
    expected_proceeds: float = 0.0


class AssetDisposalApproval(BaseModel):
    approved: bool
    remarks: str


@router.get("")
async def list_assets(
    category: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(
        require_roles(["Asset Manager", "Store Manager", "Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if category:
        filt["category"] = category
    if status:
        filt["status"] = status
    docs = await db["fixed_assets"].find(filt).sort("created_at", -1).to_list(500)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("")
async def create_asset(
    payload: AssetCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Asset Manager", "Store Manager", "Procurement Officer", "System Administrator", "Management/Admin"])
    ),
):
    db = get_db()
    dup = await db["fixed_assets"].find_one({"serial_number": payload.serial_number.strip()})
    if dup and payload.serial_number.strip() not in ("", "N/A"):
        raise HTTPException(status_code=409, detail=f"Asset with Serial Number '{payload.serial_number}' already registered ({dup['id']})")

    seq = await next_sequence_code("AST", include_year=False, pad=5)
    asset_id = f"AST-{payload.category_code.upper()[:3]}-{seq.split('-')[-1]}"
    doc = {
        "id": asset_id,
        "asset_tag": asset_id,
        "asset_name": payload.asset_name.strip(),
        "category": payload.category,
        "po_id": payload.po_id or "",
        "grn_id": payload.grn_id or "",
        "vendor_id": payload.vendor_id or "",
        "vendor_name": payload.vendor_name or "",
        "serial_number": payload.serial_number.strip(),
        "purchase_date": payload.purchase_date,
        "purchase_cost": round(payload.purchase_cost, 2),
        "warranty_expiry_date": payload.warranty_expiry_date or "",
        "location": payload.location,
        "department_name": payload.department_name,
        "custodian_type": payload.custodian_type,
        "custodian_name": payload.custodian_name,
        "status": "In Use",
        "transfer_history": [],
        "maintenance_history": [],
        "verification_history": [],
        "disposal_request": None,
        "notes": payload.notes or "",
        "created_by_id": current_user["id"],
        "created_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
    }
    await db["fixed_assets"].insert_one(doc)
    await log_audit(current_user, "ASSET_REGISTERED", "FixedAssets", "FixedAsset", asset_id, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.get("/{asset_id}/qr")
async def generate_asset_qr(
    asset_id: str,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Asset Manager", "Store Manager", "Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"])
    ),
):
    db = get_db()
    asset = await db["fixed_assets"].find_one({"id": asset_id})
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    qr_payload = (
        f"EduProcure|Tag:{asset['asset_tag']}|Name:{asset['asset_name']}|"
        f"SN:{asset['serial_number']}|Dept:{asset['department_name']}|Loc:{asset['location']}"
    )
    img = qrcode.make(qr_payload)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@router.post("/{asset_id}/transfer")
async def transfer_asset(
    asset_id: str,
    payload: AssetTransferInput,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Asset Manager", "System Administrator", "Management/Admin"])
    ),
):
    db = get_db()
    asset = await db["fixed_assets"].find_one({"id": asset_id})
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset["status"] == "Disposed":
        raise HTTPException(status_code=400, detail="Cannot transfer a disposed asset")

    entry = {
        "transfer_id": f"ATRF-{uuid.uuid4().hex[:6].upper()}",
        "from_location": asset["location"],
        "to_location": payload.new_location,
        "from_department": asset["department_name"],
        "to_department": payload.new_department,
        "from_custodian": asset["custodian_name"],
        "to_custodian": payload.new_custodian_name,
        "reason": payload.reason,
        "transferred_by": current_user["full_name"],
        "transferred_at": utc_now_iso(),
    }
    await db["fixed_assets"].update_one(
        {"id": asset_id},
        {
            "$set": {
                "location": payload.new_location,
                "department_name": payload.new_department,
                "custodian_name": payload.new_custodian_name,
                "custodian_type": payload.new_custodian_type,
            },
            "$push": {"transfer_history": entry},
        },
    )
    await log_audit(current_user, "ASSET_TRANSFERRED", "FixedAssets", "FixedAsset", asset_id, new_value=entry, reason=payload.reason)
    updated = await db["fixed_assets"].find_one({"id": asset_id})
    updated.pop("_id", None)
    return updated


@router.post("/{asset_id}/maintenance")
async def log_maintenance(
    asset_id: str,
    payload: MaintenanceCreate,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Asset Manager", "Department Head (HOD)", "System Administrator", "Management/Admin"])
    ),
):
    db = get_db()
    asset = await db["fixed_assets"].find_one({"id": asset_id})
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    # Warranty / AMC coverage guard
    today = utc_now_iso()[:10]
    under_warranty = bool(asset.get("warranty_expiry_date") and asset["warranty_expiry_date"] >= today)
    if payload.is_chargeable and under_warranty and not payload.warranty_or_amc_checked:
        raise HTTPException(status_code=400, detail="Asset is under active warranty — verify warranty/AMC coverage before chargeable repair.")

    entry = {
        "maintenance_id": f"MNT-{uuid.uuid4().hex[:6].upper()}",
        "maintenance_type": payload.maintenance_type,
        "issue_description": payload.issue_description,
        "vendor_name": payload.vendor_name or asset.get("vendor_name", ""),
        "estimated_cost": payload.estimated_cost,
        "is_chargeable": payload.is_chargeable,
        "under_warranty_at_time": under_warranty,
        "performed_date": payload.performed_date,
        "remarks": payload.remarks or "",
        "logged_by": current_user["full_name"],
        "logged_at": utc_now_iso(),
    }
    await db["fixed_assets"].update_one({"id": asset_id}, {"$push": {"maintenance_history": entry}})
    await log_audit(current_user, "ASSET_MAINTENANCE_LOGGED", "FixedAssets", "FixedAsset", asset_id, new_value=entry)
    updated = await db["fixed_assets"].find_one({"id": asset_id})
    updated.pop("_id", None)
    return updated


@router.post("/{asset_id}/verify")
async def verify_asset(
    asset_id: str,
    payload: AssetVerifyInput,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Asset Manager", "Finance Officer", "System Administrator", "Management/Admin"])
    ),
):
    db = get_db()
    asset = await db["fixed_assets"].find_one({"id": asset_id})
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    entry = {
        "verified_by": current_user["full_name"],
        "verified_at": utc_now_iso(),
        "condition": payload.condition,
        "location_confirmed": payload.location_confirmed,
        "remarks": payload.remarks,
    }
    new_status = "Needs Repair" if payload.condition == "Needs Repair" else ("Missing / Exception" if payload.condition == "Missing" else asset["status"])
    await db["fixed_assets"].update_one(
        {"id": asset_id},
        {"$set": {"status": new_status, "last_verified_at": utc_now_iso()}, "$push": {"verification_history": entry}},
    )
    await log_audit(current_user, "ASSET_VERIFIED", "FixedAssets", "FixedAsset", asset_id, new_value=entry)
    updated = await db["fixed_assets"].find_one({"id": asset_id})
    updated.pop("_id", None)
    return updated


@router.post("/{asset_id}/disposal-request")
async def request_disposal(
    asset_id: str,
    payload: AssetDisposalRequest,
    current_user: Dict[str, Any] = Depends(
        require_roles(["Asset Manager", "System Administrator", "Management/Admin"])
    ),
):
    db = get_db()
    asset = await db["fixed_assets"].find_one({"id": asset_id})
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    if asset.get("category") == "IT Hardware" and not payload.data_sanitization_completed:
        raise HTTPException(status_code=400, detail="IT Hardware disposal requires mandatory data sanitization confirmation")

    req = {
        "disposal_method": payload.disposal_method,
        "reason": payload.reason,
        "data_sanitization_completed": payload.data_sanitization_completed,
        "expected_proceeds": payload.expected_proceeds,
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user["full_name"],
        "requested_at": utc_now_iso(),
        "status": "Pending Disposal Approval",
    }
    await db["fixed_assets"].update_one(
        {"id": asset_id},
        {"$set": {"status": "Pending Disposal", "disposal_request": req}},
    )
    await log_audit(current_user, "ASSET_DISPOSAL_REQUESTED", "FixedAssets", "FixedAsset", asset_id, new_value=req, reason=payload.reason)
    await create_notification(
        title=f"Asset Disposal Approval Required: {asset_id}",
        message=f"{asset['asset_name']} proposed for {payload.disposal_method}.",
        category="FixedAssets",
        severity="warning",
        target_roles=["Finance Officer", "Principal", "Management/Admin"],
        entity_type="FixedAsset",
        entity_id=asset_id,
        action_url="/assets",
    )
    updated = await db["fixed_assets"].find_one({"id": asset_id})
    updated.pop("_id", None)
    return updated


@router.put("/{asset_id}/disposal-approve")
async def approve_disposal(
    asset_id: str,
    payload: AssetDisposalApproval,
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Principal", "Management/Admin", "System Administrator"])),
):
    db = get_db()
    asset = await db["fixed_assets"].find_one({"id": asset_id})
    if not asset or not asset.get("disposal_request"):
        raise HTTPException(status_code=404, detail="Disposal request not found")
    req = dict(asset["disposal_request"])
    await enforce_segregation_of_duties(current_user, req["requested_by_id"], "approve asset disposal", "FixedAsset", asset_id)

    req["status"] = "Approved & Disposed" if payload.approved else "Rejected"
    req["approved_by"] = current_user["full_name"]
    req["approved_at"] = utc_now_iso()
    req["approval_remarks"] = payload.remarks
    new_status = "Disposed" if payload.approved else "In Use"
    await db["fixed_assets"].update_one(
        {"id": asset_id},
        {"$set": {"status": new_status, "disposal_request": req}},
    )
    await log_audit(current_user, "ASSET_DISPOSAL_DECIDED", "FixedAssets", "FixedAsset", asset_id, new_value=new_status, reason=payload.remarks)
    updated = await db["fixed_assets"].find_one({"id": asset_id})
    updated.pop("_id", None)
    return updated
