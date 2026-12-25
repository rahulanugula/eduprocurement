from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import bcrypt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt

from app.core.config import settings
from app.core.database import get_db

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

ALL_ROLES: List[str] = [
    "Requester",
    "Department Head (HOD)",
    "Store Manager",
    "Procurement Officer",
    "Technical Evaluator",
    "Finance Officer",
    "Principal",
    "Management/Admin",
    "Asset Manager",
    "Contract Manager",
    "System Administrator",
]

ROLE_MODULES: Dict[str, List[str]] = {
    "Requester": [
        "dashboard", "requirements", "inventory_view", "notifications"
    ],
    "Department Head (HOD)": [
        "dashboard", "requirements", "budgets", "inventory_view", "requisitions",
        "annual_planning", "notifications"
    ],
    "Store Manager": [
        "dashboard", "requirements", "inventory", "receiving", "assets_view", "reports", "notifications"
    ],
    "Procurement Officer": [
        "dashboard", "requirements", "requisitions", "budgets", "vendors", "sourcing",
        "purchase_orders", "receiving", "invoices", "contracts", "annual_planning", "reports", "notifications"
    ],
    "Technical Evaluator": [
        "dashboard", "requirements", "sourcing", "receiving", "assets_view", "approvals", "notifications"
    ],
    "Finance Officer": [
        "dashboard", "budgets", "requisitions", "vendors", "sourcing", "purchase_orders",
        "receiving", "invoices", "payments", "contracts", "annual_planning", "approvals", "reports", "audit", "notifications"
    ],
    "Principal": [
        "dashboard", "requirements", "requisitions", "budgets", "vendors", "sourcing",
        "purchase_orders", "invoices", "payments", "assets", "contracts", "annual_planning",
        "approvals", "reports", "audit", "notifications"
    ],
    "Management/Admin": [
        "dashboard", "requirements", "requisitions", "budgets", "vendors", "sourcing",
        "purchase_orders", "receiving", "inventory", "invoices", "payments", "assets",
        "contracts", "annual_planning", "approvals", "reports", "audit", "notifications"
    ],
    "Asset Manager": [
        "dashboard", "inventory", "receiving", "assets", "contracts", "reports", "notifications"
    ],
    "Contract Manager": [
        "dashboard", "vendors", "sourcing", "purchase_orders", "receiving", "contracts",
        "approvals", "reports", "notifications"
    ],
    "System Administrator": [
        "dashboard", "requirements", "requisitions", "budgets", "vendors", "sourcing",
        "purchase_orders", "receiving", "inventory", "invoices", "payments", "assets",
        "contracts", "annual_planning", "approvals", "reports", "audit", "users", "settings", "notifications"
    ],
}


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False


def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def get_effective_roles(user: Dict[str, Any]) -> List[str]:
    roles = list(user.get("roles") or [])
    primary = user.get("role")
    if primary and primary not in roles:
        roles.insert(0, primary)
    for d in user.get("active_delegations") or []:
        d_role = d.get("delegated_role")
        if d_role and d_role not in roles:
            roles.append(d_role)
    return roles


def get_base_roles(user: Dict[str, Any]) -> List[str]:
    roles = list(user.get("roles") or [])
    primary = user.get("role")
    if primary and primary not in roles:
        roles.insert(0, primary)
    return roles


def user_has_any_role(user: Dict[str, Any], allowed_roles: List[str]) -> bool:
    roles = set(get_effective_roles(user))
    if "System Administrator" in roles and "System Administrator" in allowed_roles:
        return True
    return bool(roles.intersection(allowed_roles))


def is_pure_requester(user: Dict[str, Any]) -> bool:
    """True only when user has no operational/management role beyond Requester."""
    roles = set(get_effective_roles(user))
    return roles == {"Requester"} or (bool(roles) and roles.issubset({"Requester"}))


def is_requester(user: Dict[str, Any]) -> bool:
    return is_pure_requester(user)


def get_user_assigned_departments(user: Dict[str, Any]) -> set:
    assigned = set(user.get("department_ids") or [])
    if user.get("department_id"):
        assigned.add(user["department_id"])
    return {d for d in assigned if d}


def can_view_requirement(user: Dict[str, Any], requirement: Dict[str, Any]) -> bool:
    """Union resource-level requirement scope across all effective roles."""
    roles = set(get_effective_roles(user))
    uid = user.get("id")
    if roles.intersection({"System Administrator", "Management/Admin", "Principal"}):
        return True
    if "Department Head (HOD)" in roles:
        assigned = get_user_assigned_departments(user)
        if requirement.get("department_id") and requirement["department_id"] in assigned:
            return True
    if "Store Manager" in roles:
        if requirement.get("status") in {
            "Approved", "Stock Check", "Partially Reserved", "Stock Reserved", "Partially Fulfilled",
            "Pending Stock", "Issued - Awaiting Acknowledgement",
            "Receipt Discrepancy - Under Review", "Pending Classification",
            "External / Service Pending", "Fulfilled", "Closed",
        }:
            return True
    if "Requester" in roles:
        if requirement.get("requester_id") == uid:
            return True
        if uid and uid in (requirement.get("designated_recipient_ids") or []):
            return True
    return False


def require_phase1_pr_enabled() -> None:
    if settings.PHASE1_PR_DISABLED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Phase 1 operates without Purchase Requisitions (PR). Creating or modifying PR or downstream purchasing records is disabled.",
        )


def require_requirement_scope(user: Dict[str, Any], requirement: Dict[str, Any]) -> None:
    if not can_view_requirement(user, requirement):
        raise HTTPException(status_code=404, detail="Requirement not found")


async def get_current_user(token: str = Depends(oauth2_scheme)) -> Dict[str, Any]:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        user_id: Optional[str] = payload.get("sub")
        if not user_id:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    db = get_db()
    user = await db["users"].find_one({"id": user_id})
    if not user:
        raise credentials_exception
    if not user.get("is_active", True):
        raise HTTPException(status_code=403, detail="User account is inactive")

    user.pop("hashed_password", None)
    # Attach active incoming delegations using school-local date / ISO comparison
    from app.core.validation import school_today
    today_str = school_today().isoformat()
    now_iso = datetime.now(timezone.utc).isoformat()
    delegations = await db["delegations"].find({
        "delegate_id": user_id,
        "status": "Active",
    }).to_list(50)
    active_delegations = []
    for d in delegations:
        start = str(d.get("start_date", ""))
        end = str(d.get("end_date", "9999-12-31"))
        start_cmp = now_iso if "T" in start else today_str
        end_cmp = now_iso if "T" in end else today_str
        if start <= start_cmp and end_cmp <= end:
            active_delegations.append(d)
    user["active_delegations"] = active_delegations

    # Merge any HOD department assignments from departments collection
    hod_depts = await db["departments"].find({"hod_user_id": user_id, "is_active": {"$ne": False}}).to_list(50)
    dept_ids = list(dict.fromkeys(
        ([user["department_id"]] if user.get("department_id") else [])
        + list(user.get("department_ids") or [])
        + [d["id"] for d in hod_depts if d.get("id")]
    ))
    if dept_ids:
        user["department_ids"] = dept_ids
    return user


def require_roles(allowed_roles: List[str]):
    async def _checker(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if user_has_any_role(current_user, allowed_roles):
            return current_user
        # Check delegated roles
        for d in current_user.get("active_delegations", []):
            if d.get("delegated_role") in allowed_roles:
                return current_user
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permission denied. Required roles: {', '.join(allowed_roles)}",
        )
    return _checker


async def enforce_segregation_of_duties(
    actor: Dict[str, Any],
    owner_id: Optional[str],
    action_label: str,
    entity_type: str,
    entity_id: str,
    allow_system_admin_override: bool = False,
) -> None:
    """Enforce Segregation of Duties (SoD): actor cannot approve/verify their own transaction."""
    if not owner_id:
        return
    if actor.get("id") == owner_id:
        db = get_db()
        cfg = await db["system_configurations"].find_one({"key": "governance_policies"})
        strict_sod = True if not cfg else cfg.get("value", {}).get("strict_sod", True)
        if strict_sod:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Segregation of Duties violation: You cannot {action_label} your own "
                    f"{entity_type} ({entity_id}). Another authorized officer must perform this action."
                ),
            )


async def check_conflict_of_interest(actor: Dict[str, Any], vendor_id: Optional[str], entity_label: str) -> None:
    if not vendor_id:
        return
    db = get_db()
    coi = await db["conflict_of_interest"].find_one({
        "user_id": actor.get("id"),
        "vendor_id": vendor_id,
        "status": "Active",
    })
    if coi:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Conflict of Interest recusal enforced: User {actor.get('full_name')} has an active "
                f"COI declaration for vendor {vendor_id} and cannot evaluate or approve {entity_label}."
            ),
        )
