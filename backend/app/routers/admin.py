import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pathlib import Path
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    ALL_ROLES,
    ROLE_MODULES,
    get_current_user,
    get_password_hash,
    require_roles,
    can_view_requirement,
    get_effective_roles,
    get_user_assigned_departments,
    is_pure_requester,
)
from app.core.validation import validate_meaningful_text, validate_uploaded_file_bytes

router = APIRouter(prefix="/api/admin", tags=["Administration & Governance"])
uploads_router = APIRouter(prefix="/uploads", tags=["Attachments"])


async def validate_requirement_attachments(
    db: Any,
    attachments: List[Dict[str, Any]],
    current_user: Dict[str, Any],
    existing_attachments: Optional[List[Dict[str, Any]]] = None,
) -> None:
    existing_urls = {file.get("url") for file in (existing_attachments or []) if file.get("url")}
    elevated = bool(set(get_effective_roles(current_user)).intersection({"System Administrator", "Management/Admin"}))
    for file in attachments:
        url = file.get("url")
        if url in existing_urls:
            continue
        stored_name = Path(url or "").name
        file_id = file.get("file_id")
        if not stored_name or url != f"/uploads/{stored_name}" or not file_id:
            raise HTTPException(status_code=400, detail="Each attachment must reference a valid uploaded file")
        record = await db["uploaded_files"].find_one({"id": file_id, "stored_name": stored_name})
        if not record:
            raise HTTPException(status_code=400, detail="An attachment upload could not be verified")
        if record.get("uploaded_by_id") != current_user.get("id") and not elevated:
            raise HTTPException(status_code=403, detail="You may attach only files uploaded by your account")


class UserCreate(BaseModel):
    full_name: str
    email: str
    password: str = "Demo@123"
    role: str
    roles: Optional[List[str]] = None
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    designation: Optional[str] = ""
    phone: Optional[str] = ""
    is_active: bool = True


class UserUpdate(BaseModel):
    full_name: Optional[str] = None
    role: Optional[str] = None
    roles: Optional[List[str]] = None
    department_id: Optional[str] = None
    department_name: Optional[str] = None
    designation: Optional[str] = None
    phone: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


class DepartmentCreate(BaseModel):
    code: str
    name: str
    hod_user_id: Optional[str] = None
    hod_name: Optional[str] = None
    cost_center: Optional[str] = ""
    description: Optional[str] = ""


class ConfigUpdate(BaseModel):
    value: Any
    reason: str = "Configuration updated by administrator"


class DelegationCreate(BaseModel):
    delegate_id: str
    delegated_role: str
    start_date: str
    end_date: str
    reason: str
    scope_limit_amount: Optional[float] = None


class COICreate(BaseModel):
    user_id: str
    vendor_id: str
    vendor_name: str
    relationship_type: str
    details: str


class ExceptionCreate(BaseModel):
    exception_type: str  # Single-Source, Fewer-Quotations, Emergency, Budget-Override, Direct-Purchase-Limit, Policy-Override
    entity_type: str
    entity_id: str
    description: str
    justification: str
    financial_impact: float = 0.0
    compensating_controls: Optional[str] = ""


class ExceptionDecision(BaseModel):
    status: str  # Approved, Rejected, Closed
    remarks: str


@router.get("/roles")
async def list_roles(current_user: Dict[str, Any] = Depends(get_current_user)):
    return [
        {"role": r, "modules": ROLE_MODULES.get(r, [])}
        for r in ALL_ROLES
    ]


@router.get("/users")
async def list_users(
    current_user: Dict[str, Any] = Depends(require_roles(["System Administrator", "Management/Admin", "Principal"])),
):
    db = get_db()
    users = await db["users"].find({}).sort("full_name", 1).to_list(200)
    res = []
    for u in users:
        item = {k: v for k, v in u.items() if k not in ("hashed_password", "_id")}
        res.append(item)
    return res


@router.post("/users")
async def create_user(
    payload: UserCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["System Administrator", "Management/Admin"])),
):
    db = get_db()
    email = payload.email.strip().lower()
    if payload.role not in ALL_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role '{payload.role}'")
    existing = await db["users"].find_one({"email": email})
    if existing:
        raise HTTPException(status_code=409, detail="User with this email already exists")

    roles = list(dict.fromkeys([payload.role] + (payload.roles or [])))
    for r in roles:
        if r not in ALL_ROLES:
            raise HTTPException(status_code=400, detail=f"Invalid role '{r}'")

    user_id = f"USR-{uuid.uuid4().hex[:8].upper()}"
    doc = {
        "id": user_id,
        "full_name": payload.full_name.strip(),
        "email": email,
        "hashed_password": get_password_hash(payload.password),
        "role": payload.role,
        "roles": roles,
        "department_id": payload.department_id or "",
        "department_name": payload.department_name or "",
        "designation": payload.designation or payload.role,
        "phone": payload.phone or "",
        "is_active": payload.is_active,
        "is_demo": False,
        "created_at": utc_now_iso(),
    }
    await db["users"].insert_one(doc)
    await log_audit(
        current_user, "USER_CREATED", "Users", "User", user_id,
        new_value={"email": email, "role": payload.role, "roles": roles},
        reason="New user onboarded",
    )
    doc.pop("hashed_password", None)
    doc.pop("_id", None)
    return doc


@router.put("/users/{user_id}")
async def update_user(
    user_id: str,
    payload: UserUpdate,
    current_user: Dict[str, Any] = Depends(require_roles(["System Administrator", "Management/Admin"])),
):
    db = get_db()
    existing = await db["users"].find_one({"id": user_id})
    if not existing:
        raise HTTPException(status_code=404, detail="User not found")

    updates: Dict[str, Any] = {}
    if payload.full_name is not None:
        updates["full_name"] = payload.full_name.strip()
    if payload.role is not None:
        if payload.role not in ALL_ROLES:
            raise HTTPException(status_code=400, detail="Invalid role")
        updates["role"] = payload.role
    if payload.roles is not None:
        for r in payload.roles:
            if r not in ALL_ROLES:
                raise HTTPException(status_code=400, detail=f"Invalid role '{r}'")
        primary = updates.get("role", existing["role"])
        updates["roles"] = list(dict.fromkeys([primary] + payload.roles))
    elif "role" in updates:
        updates["roles"] = list(dict.fromkeys([updates["role"]] + existing.get("roles", [])))
    if payload.department_id is not None:
        updates["department_id"] = payload.department_id
    if payload.department_name is not None:
        updates["department_name"] = payload.department_name
    if payload.designation is not None:
        updates["designation"] = payload.designation
    if payload.phone is not None:
        updates["phone"] = payload.phone
    if payload.is_active is not None:
        updates["is_active"] = payload.is_active
    if payload.password:
        updates["hashed_password"] = get_password_hash(payload.password)

    if updates:
        await db["users"].update_one({"id": user_id}, {"$set": updates})
        await log_audit(
            current_user, "USER_UPDATED", "Users", "User", user_id,
            previous_value={"role": existing.get("role"), "is_active": existing.get("is_active")},
            new_value={k: v for k, v in updates.items() if k != "hashed_password"},
        )
    updated = await db["users"].find_one({"id": user_id})
    updated.pop("hashed_password", None)
    updated.pop("_id", None)
    return updated


@router.get("/departments")
async def list_departments(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = set(get_effective_roles(current_user))
    filt: Dict[str, Any] = {}
    if not roles.intersection({
        "System Administrator", "Management/Admin", "Principal",
        "Procurement Officer", "Finance Officer", "Store Manager",
        "Asset Manager", "Contract Manager",
    }):
        assigned = list(get_user_assigned_departments(current_user))
        filt["id"] = {"$in": assigned} if assigned else "__none__"
    docs = await db["departments"].find(filt).sort("name", 1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/departments")
async def create_department(
    payload: DepartmentCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["System Administrator", "Management/Admin"])),
):
    db = get_db()
    dup = await db["departments"].find_one({"code": payload.code.strip().upper()})
    if dup:
        raise HTTPException(status_code=409, detail="Department code already exists")
    dept_id = f"DEP-{payload.code.strip().upper()}"
    doc = {
        "id": dept_id,
        "code": payload.code.strip().upper(),
        "name": payload.name.strip(),
        "hod_user_id": payload.hod_user_id or "",
        "hod_name": payload.hod_name or "",
        "cost_center": payload.cost_center or "",
        "description": payload.description or "",
        "is_active": True,
        "created_at": utc_now_iso(),
    }
    await db["departments"].insert_one(doc)
    await log_audit(current_user, "DEPARTMENT_CREATED", "Settings", "Department", dept_id, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.get("/configurations")
async def list_configurations(
    current_user: Dict[str, Any] = Depends(
        require_roles(["System Administrator", "Management/Admin", "Principal", "Finance Officer", "Procurement Officer"])
    ),
):
    db = get_db()
    docs = await db["system_configurations"].find({}).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.put("/configurations/{config_key}")
async def update_configuration(
    config_key: str,
    payload: ConfigUpdate,
    current_user: Dict[str, Any] = Depends(require_roles(["System Administrator", "Management/Admin", "Principal"])),
):
    db = get_db()
    existing = await db["system_configurations"].find_one({"key": config_key})
    prev = existing.get("value") if existing else None
    await db["system_configurations"].update_one(
        {"key": config_key},
        {
            "$set": {
                "key": config_key,
                "value": payload.value,
                "updated_at": utc_now_iso(),
                "updated_by": current_user["full_name"],
            }
        },
        upsert=True,
    )
    await log_audit(
        current_user, "CONFIG_UPDATED", "Settings", "SystemConfiguration", config_key,
        previous_value=prev, new_value=payload.value, reason=payload.reason,
    )
    updated = await db["system_configurations"].find_one({"key": config_key})
    updated.pop("_id", None)
    return updated


@router.get("/delegations")
async def list_delegations(current_user: Dict[str, Any] = Depends(get_current_user)):
    if is_pure_requester(current_user):
        raise HTTPException(status_code=403, detail="Delegations are not available for requester accounts")
    db = get_db()
    roles = set(get_effective_roles(current_user))
    filt: Dict[str, Any] = {}
    if not roles.intersection({"System Administrator", "Management/Admin", "Principal"}):
        uid = current_user["id"]
        filt = {"$or": [{"delegator_id": uid}, {"delegate_id": uid}]}
    docs = await db["delegations"].find(filt).sort("created_at", -1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/delegations")
async def create_delegation(
    payload: DelegationCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if is_pure_requester(current_user):
        raise HTTPException(status_code=403, detail="Requester accounts cannot delegate roles")
    db = get_db()
    delegate = await db["users"].find_one({"id": payload.delegate_id})
    if not delegate:
        raise HTTPException(status_code=404, detail="Delegate user not found")
    if payload.delegate_id == current_user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delegate approval authority to yourself")
    if payload.delegated_role not in ALL_ROLES:
        raise HTTPException(status_code=400, detail="Invalid role")
    actor_roles = set(get_effective_roles(current_user))
    if not actor_roles.intersection({"System Administrator", "Management/Admin"}) and payload.delegated_role not in actor_roles:
        raise HTTPException(status_code=403, detail="You may only delegate a role you currently hold")
    reason = validate_meaningful_text(payload.reason, "Delegation reason", required=True, max_length=500)

    del_id = f"DEL-{uuid.uuid4().hex[:8].upper()}"
    doc = {
        "id": del_id,
        "delegator_id": current_user["id"],
        "delegator_name": current_user["full_name"],
        "delegate_id": delegate["id"],
        "delegate_name": delegate["full_name"],
        "delegated_role": payload.delegated_role,
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "reason": payload.reason,
        "scope_limit_amount": payload.scope_limit_amount,
        "status": "Active",
        "created_at": utc_now_iso(),
    }
    await db["delegations"].insert_one(doc)
    await log_audit(
        current_user, "DELEGATION_CREATED", "Governance", "Delegation", del_id,
        new_value=doc, reason=payload.reason,
    )
    await create_notification(
        title="Approval Authority Delegated",
        message=f"{current_user['full_name']} delegated {payload.delegated_role} authority to you until {payload.end_date}.",
        category="Governance",
        severity="info",
        target_user_ids=[delegate["id"]],
        entity_type="Delegation",
        entity_id=del_id,
        action_url="/governance",
    )
    doc.pop("_id", None)
    return doc


@router.put("/delegations/{del_id}/revoke")
async def revoke_delegation(del_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    d = await db["delegations"].find_one({"id": del_id})
    if not d:
        raise HTTPException(status_code=404, detail="Delegation not found")
    if d["delegator_id"] != current_user["id"] and current_user["role"] not in ("System Administrator", "Management/Admin"):
        raise HTTPException(status_code=403, detail="Only the delegator or administrator can revoke this delegation")
    await db["delegations"].update_one({"id": del_id}, {"$set": {"status": "Revoked", "revoked_at": utc_now_iso()}})
    await log_audit(current_user, "DELEGATION_REVOKED", "Governance", "Delegation", del_id, previous_value=d["status"], new_value="Revoked")
    return {"message": "Delegation revoked"}


@router.get("/conflict-of-interest")
async def list_coi(current_user: Dict[str, Any] = Depends(get_current_user)):
    if is_pure_requester(current_user):
        raise HTTPException(status_code=403, detail="Conflict-of-interest records are restricted")
    db = get_db()
    roles = set(get_effective_roles(current_user))
    filt: Dict[str, Any] = {}
    if not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Finance Officer", "Procurement Officer"}):
        filt["user_id"] = current_user["id"]
    docs = await db["conflict_of_interest"].find(filt).sort("declared_at", -1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/conflict-of-interest")
async def create_coi(payload: COICreate, current_user: Dict[str, Any] = Depends(get_current_user)):
    if is_pure_requester(current_user):
        raise HTTPException(status_code=403, detail="Conflict-of-interest declarations are restricted")
    db = get_db()
    roles = set(get_effective_roles(current_user))
    if payload.user_id != current_user["id"] and not roles.intersection({"System Administrator", "Management/Admin", "Principal"}):
        raise HTTPException(status_code=403, detail="You may only submit a COI declaration for yourself")
    target_user = await db["users"].find_one({"id": payload.user_id})
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")
    coi_id = f"COI-{uuid.uuid4().hex[:8].upper()}"
    doc = {
        "id": coi_id,
        "user_id": target_user["id"],
        "user_name": target_user["full_name"],
        "vendor_id": payload.vendor_id,
        "vendor_name": payload.vendor_name,
        "relationship_type": payload.relationship_type,
        "details": payload.details,
        "status": "Active",
        "declared_at": utc_now_iso(),
        "recorded_by": current_user["full_name"],
    }
    await db["conflict_of_interest"].insert_one(doc)
    await log_audit(current_user, "COI_DECLARED", "Governance", "ConflictOfInterest", coi_id, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.get("/exceptions")
async def list_exceptions(current_user: Dict[str, Any] = Depends(get_current_user)):
    if is_pure_requester(current_user):
        raise HTTPException(status_code=403, detail="Governance exceptions are restricted")
    db = get_db()
    roles = set(get_effective_roles(current_user))
    filt: Dict[str, Any] = {}
    if not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Finance Officer", "Procurement Officer"}):
        filt["requested_by_id"] = current_user["id"]
    docs = await db["exceptions"].find(filt).sort("created_at", -1).to_list(200)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/exceptions")
async def create_exception(payload: ExceptionCreate, current_user: Dict[str, Any] = Depends(get_current_user)):
    if is_pure_requester(current_user):
        raise HTTPException(status_code=403, detail="Requester accounts cannot log governance exceptions")
    db = get_db()
    exc_id = await next_sequence_code("EXC", include_year=False, pad=4)
    doc = {
        "id": exc_id,
        "exception_number": exc_id,
        "exception_type": payload.exception_type,
        "entity_type": payload.entity_type,
        "entity_id": payload.entity_id,
        "description": payload.description,
        "justification": payload.justification,
        "financial_impact": payload.financial_impact,
        "compensating_controls": payload.compensating_controls or "",
        "status": "Pending Approval",
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "approved_by": None,
        "approved_at": None,
        "remarks": "",
    }
    await db["exceptions"].insert_one(doc)
    await log_audit(current_user, "EXCEPTION_LOGGED", "Governance", "Exception", exc_id, new_value=doc, reason=payload.justification)
    await create_notification(
        title=f"Governance Exception Logged: {exc_id}",
        message=f"{payload.exception_type} on {payload.entity_type} {payload.entity_id} requires Management/Principal review.",
        category="Governance",
        severity="warning",
        target_roles=["Principal", "Management/Admin", "Finance Officer"],
        entity_type="Exception",
        entity_id=exc_id,
        action_url="/governance",
    )
    doc.pop("_id", None)
    return doc


@router.put("/exceptions/{exc_id}/decision")
async def decide_exception(
    exc_id: str,
    payload: ExceptionDecision,
    current_user: Dict[str, Any] = Depends(require_roles(["Principal", "Management/Admin", "Finance Officer"])),
):
    db = get_db()
    exc = await db["exceptions"].find_one({"id": exc_id})
    if not exc:
        raise HTTPException(status_code=404, detail="Exception not found")
    if exc.get("requested_by_id") == current_user["id"]:
        raise HTTPException(status_code=403, detail="Segregation of Duties: You cannot approve an exception you logged.")
    await db["exceptions"].update_one(
        {"id": exc_id},
        {
            "$set": {
                "status": payload.status,
                "approved_by": current_user["full_name"],
                "approved_by_id": current_user["id"],
                "approved_at": utc_now_iso(),
                "remarks": payload.remarks,
            }
        },
    )
    await log_audit(
        current_user, "EXCEPTION_DECIDED", "Governance", "Exception", exc_id,
        previous_value=exc["status"], new_value=payload.status, reason=payload.remarks,
    )
    updated = await db["exceptions"].find_one({"id": exc_id})
    updated.pop("_id", None)
    return updated


@router.get("/audit-logs")
async def list_audit_logs(
    module: Optional[str] = Query(None),
    entity_id: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    limit: int = Query(200, le=500),
    current_user: Dict[str, Any] = Depends(require_roles(["System Administrator", "Management/Admin", "Principal", "Finance Officer"])),
):
    db = get_db()
    filt: Dict[str, Any] = {}
    if module:
        filt["module"] = module
    if entity_id:
        filt["entity_id"] = entity_id
    if user_id:
        filt["user_id"] = user_id
    docs = await db["audit_logs"].find(filt).sort("timestamp", -1).limit(limit).to_list(limit)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/uploads")
async def upload_file(
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    content = await file.read()
    safe_name = validate_uploaded_file_bytes(file.filename or "", content)
    file_id = uuid.uuid4().hex[:10]
    stored_name = f"{file_id}_{safe_name}"
    dest = Path(settings.UPLOAD_DIR) / stored_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    await get_db()["uploaded_files"].insert_one({
        "id": file_id, "stored_name": stored_name, "filename": safe_name,
        "uploaded_by_id": current_user["id"], "uploaded_by": current_user["full_name"],
        "size": len(content), "created_at": utc_now_iso(),
    })
    return {
        "file_id": file_id,
        "filename": safe_name,
        "url": f"/uploads/{stored_name}",
        "size": len(content),
        "uploaded_by": current_user["full_name"],
        "uploaded_at": utc_now_iso(),
    }


@uploads_router.get("/{stored_name}")
async def download_attachment(stored_name: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    safe_name = Path(stored_name).name
    if safe_name != stored_name or not safe_name:
        raise HTTPException(status_code=404, detail="Attachment not found")
    path = (Path(settings.UPLOAD_DIR) / safe_name).resolve()
    root = Path(settings.UPLOAD_DIR).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(status_code=404, detail="Attachment not found")

    db = get_db()
    attachment_url = f"/uploads/{safe_name}"
    upload_record = await db["uploaded_files"].find_one({"stored_name": safe_name})
    roles = set(get_effective_roles(current_user))
    uid = current_user.get("id")
    if upload_record and upload_record.get("uploaded_by_id") == uid:
        return FileResponse(path, filename=safe_name)

    found = False
    for collection_name in ("requirements", "purchase_requisitions", "goods_receipts", "rfqs", "invoices"):
        document = await db[collection_name].find_one({"attachments.url": attachment_url})
        if not document:
            continue
        if collection_name == "requirements":
            allowed = can_view_requirement(current_user, document)
            if allowed and "Store Manager" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Department Head (HOD)"}):
                try:
                    from app.routers.requirements import _require_requirement_access
                    await _require_requirement_access(db, current_user, document)
                except HTTPException:
                    allowed = False
        elif collection_name == "purchase_requisitions":
            allowed_roles = {"Procurement Officer", "Department Head (HOD)", "Store Manager", "Principal", "Management/Admin", "Finance Officer", "System Administrator"}
            allowed = bool(roles.intersection(allowed_roles))
            if allowed and "Department Head (HOD)" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal", "Procurement Officer", "Finance Officer"}):
                assigned = get_user_assigned_departments(current_user)
                allowed = document.get("department_id") in assigned
        elif collection_name == "goods_receipts":
            allowed = bool(roles.intersection({"Store Manager", "Procurement Officer", "Finance Officer", "Asset Manager", "Principal", "Management/Admin", "System Administrator"}))
        elif collection_name == "rfqs":
            allowed = bool(roles.intersection({"Procurement Officer", "Technical Evaluator", "Contract Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"}))
        else:  # invoices
            allowed = bool(roles.intersection({"Procurement Officer", "Finance Officer", "Principal", "Management/Admin", "System Administrator"}))
        if allowed:
            found = True
            break
    if not found:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return FileResponse(path, filename=safe_name)
