from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException

from app.core.database import get_db
from app.core.security import get_current_user, get_effective_roles, can_view_requirement

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


async def _resolve_entity_status(db: Any, notification: Dict[str, Any]) -> Dict[str, Any]:
    entity_type = notification.get("entity_type")
    entity_id = notification.get("entity_id")
    if entity_type == "Requirement" and entity_id:
        req = await db["requirements"].find_one({"id": entity_id})
        if req:
            status = req.get("status", "")
            actionable = status in {
                "Returned for Modification", "Submitted", "Under Review",
                "Stock Check", "Stock Reserved", "Partially Fulfilled",
                "Issued - Awaiting Acknowledgement", "Receipt Discrepancy - Under Review",
            }
            return {
                "current_status": status,
                "current_actionable": actionable,
                "current_label": f"Current status: {status}",
            }
    elif entity_type == "StockIssue" and entity_id:
        issue = await db["stock_issues"].find_one({"id": entity_id})
        if issue:
            r_status = issue.get("receipt_status") or issue.get("status", "")
            actionable = r_status in {"Awaiting Acknowledgement", "Discrepancy - Under Review", "Partially Acknowledged"}
            return {
                "current_status": r_status,
                "current_actionable": actionable,
                "current_label": f"Current receipt status: {r_status}",
            }
    return {"current_status": None, "current_actionable": False, "current_label": None}


async def _visible_to(db: Any, notification: Dict[str, Any], user: Dict[str, Any]) -> bool:
    roles = set(get_effective_roles(user))
    targeted_roles = set(notification.get("target_roles") or [])
    targeted_users = set(notification.get("target_user_ids") or [])
    if not targeted_roles and not targeted_users:
        return False
    targeted = user.get("id") in targeted_users or bool(roles.intersection(targeted_roles))
    if not targeted:
        return False
    entity_type = notification.get("entity_type")
    entity_id = notification.get("entity_id")
    requirement = None
    if entity_type == "Requirement":
        requirement = await db["requirements"].find_one({"id": entity_id})
    elif entity_type == "StockIssue":
        issue = await db["stock_issues"].find_one({"id": entity_id})
        if issue and issue.get("reference_type") == "Requirement":
            requirement = await db["requirements"].find_one({"id": issue.get("reference_id")})
            if requirement and issue.get("alternate_recipient_id") == user.get("id"):
                return True
    if entity_type in {"Requirement", "StockIssue"}:
        return bool(requirement and can_view_requirement(user, requirement))
    return True


@router.get("")
async def list_my_notifications(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    uid = current_user["id"]
    all_docs = await db["notifications"].find({}).sort("created_at", -1).limit(100).to_list(100)
    visible: List[Dict[str, Any]] = []
    for n in all_docs:
        match = await _visible_to(db, n, current_user)
        if match:
            item = dict(n)
            item.pop("_id", None)
            item["is_read"] = uid in (item.get("read_by") or [])
            item.update(await _resolve_entity_status(db, item))
            visible.append(item)
    return visible


@router.put("/{notif_id}/read")
async def mark_read(notif_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    n = await db["notifications"].find_one({"id": notif_id})
    if not n or not await _visible_to(db, n, current_user):
        raise HTTPException(status_code=404, detail="Notification not found")
    await db["notifications"].update_one(
        {"id": notif_id},
        {"$addToSet": {"read_by": current_user["id"]}},
    )
    return {"message": "Marked as read"}


@router.put("/read-all")
async def mark_all_read(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    visible = await db["notifications"].find({}).to_list(1000)
    ids = [n["id"] for n in visible if await _visible_to(db, n, current_user)]
    if ids:
        await db["notifications"].update_many(
            {"id": {"$in": ids}},
            {"$addToSet": {"read_by": current_user["id"]}},
        )
    return {"message": "All notifications marked as read"}
