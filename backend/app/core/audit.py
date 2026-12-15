import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.database import get_db


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def next_sequence_code(prefix: str, include_year: bool = True, pad: int = 5) -> str:
    """Generate sequential blueprint-aligned IDs like REQ-2026-00001 or VEN-00001."""
    db = get_db()
    year_str = str(datetime.now(timezone.utc).year)
    counter_key = f"{prefix}-{year_str}" if include_year else prefix
    existing = await db["counters"].find_one({"key": counter_key})
    if not existing:
        await db["counters"].insert_one({"key": counter_key, "seq": 1})
        seq = 1
    else:
        seq = int(existing.get("seq", 0)) + 1
        await db["counters"].update_one({"key": counter_key}, {"$set": {"seq": seq}})
    if include_year:
        return f"{prefix}-{year_str}-{seq:0{pad}d}"
    return f"{prefix}-{seq:0{pad}d}"


def _sanitize_audit_value(val: Any) -> Any:
    if isinstance(val, dict):
        return {k: _sanitize_audit_value(v) for k, v in val.items() if k != "_id"}
    if isinstance(val, list):
        return [_sanitize_audit_value(v) for v in val]
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    return str(val)


async def log_audit(
    user: Optional[Dict[str, Any]],
    action: str,
    module: str,
    entity_type: str,
    entity_id: str,
    previous_value: Any = None,
    new_value: Any = None,
    reason: Optional[str] = None,
    approval_ref: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    db = get_db()
    audit_id = f"AUD-{uuid.uuid4().hex[:10].upper()}"
    entry = {
        "id": audit_id,
        "timestamp": utc_now_iso(),
        "user_id": user.get("id") if user else "SYSTEM",
        "user_name": user.get("full_name") if user else "System Automation",
        "user_role": user.get("role") if user else "System",
        "action": action,
        "module": module,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "previous_value": _sanitize_audit_value(previous_value),
        "new_value": _sanitize_audit_value(new_value),
        "reason": reason or "",
        "approval_ref": approval_ref or "",
        "metadata": _sanitize_audit_value(metadata or {}),
    }
    await db["audit_logs"].insert_one(entry)
    return audit_id


async def create_notification(
    title: str,
    message: str,
    category: str,
    severity: str = "info",  # info, warning, urgent
    target_roles: Optional[List[str]] = None,
    target_user_ids: Optional[List[str]] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    action_url: Optional[str] = None,
) -> str:
    db = get_db()
    notif_id = f"NTF-{uuid.uuid4().hex[:10].upper()}"
    doc = {
        "id": notif_id,
        "created_at": utc_now_iso(),
        "title": title,
        "message": message,
        "category": category,
        "severity": severity,
        "target_roles": target_roles or [],
        "target_user_ids": target_user_ids or [],
        "entity_type": entity_type or "",
        "entity_id": entity_id or "",
        "action_url": action_url or "/",
        "read_by": [],
        "is_demo": False,
    }
    await db["notifications"].insert_one(doc)
    return notif_id


async def get_config_value(key: str, default: Any = None) -> Any:
    db = get_db()
    doc = await db["system_configurations"].find_one({"key": key})
    if not doc:
        return default
    return doc.get("value", default)
