import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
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
)

router = APIRouter(prefix="/api/admin", tags=["Administration & Governance"])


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
async def list_users(current_user: Dict[str, Any] = Depends(get_current_user)):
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
    docs = await db["departments"].find({}).sort("name", 1).to_list(100)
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
async def list_configurations(current_user: Dict[str, Any] = Depends(get_current_user)):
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
    db = get_db()
    docs = await db["delegations"].find({}).sort("created_at", -1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/delegations")
async def create_delegation(
    payload: DelegationCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    delegate = await db["users"].find_one({"id": payload.delegate_id})
    if not delegate:
        raise HTTPException(status_code=404, detail="Delegate user not found")
    if payload.delegate_id == current_user["id"]:
        raise HTTPException(status_code=400, detail="Cannot delegate approval authority to yourself")
    if payload.delegated_role not in ALL_ROLES:
        raise HTTPException(status_code=400, detail="Invalid role")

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
    db = get_db()
    docs = await db["conflict_of_interest"].find({}).sort("declared_at", -1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/conflict-of-interest")
async def create_coi(payload: COICreate, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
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
    db = get_db()
    docs = await db["exceptions"].find({}).sort("created_at", -1).to_list(200)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/exceptions")
async def create_exception(payload: ExceptionCreate, current_user: Dict[str, Any] = Depends(get_current_user)):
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
    safe_name = Path(file.filename or "attachment.bin").name.replace(" ", "_")
    file_id = uuid.uuid4().hex[:10]
    stored_name = f"{file_id}_{safe_name}"
    dest = Path(settings.UPLOAD_DIR) / stored_name
    content = await file.read()
    if len(content) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File size exceeds 15 MB limit")
    dest.write_bytes(content)
    return {
        "file_id": file_id,
        "filename": safe_name,
        "url": f"/uploads/{stored_name}",
        "size": len(content),
        "uploaded_by": current_user["full_name"],
        "uploaded_at": utc_now_iso(),
    }
