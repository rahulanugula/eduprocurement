from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException

from app.core.database import get_db
from app.core.security import get_current_user, get_effective_roles

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


def _visible_to(notification: Dict[str, Any], user: Dict[str, Any]) -> bool:
    roles = set(get_effective_roles(user))
    targeted_roles = set(notification.get("target_roles") or [])
    targeted_users = set(notification.get("target_user_ids") or [])
    if not targeted_roles and not targeted_users:
        return False
    return user.get("id") in targeted_users or bool(roles.intersection(targeted_roles))


@router.get("")
async def list_my_notifications(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = get_effective_roles(current_user)
    uid = current_user["id"]
    all_docs = await db["notifications"].find({}).sort("created_at", -1).limit(100).to_list(100)
    visible: List[Dict[str, Any]] = []
    for n in all_docs:
        match = _visible_to(n, current_user)
        if match:
            n.pop("_id", None)
            n["is_read"] = uid in (n.get("read_by") or [])
            visible.append(n)
    return visible


@router.put("/{notif_id}/read")
async def mark_read(notif_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    n = await db["notifications"].find_one({"id": notif_id})
    if not n or not _visible_to(n, current_user):
        raise HTTPException(status_code=404, detail="Notification not found")
    await db["notifications"].update_one(
        {"id": notif_id},
        {"$addToSet": {"read_by": current_user["id"]}},
    )
    return {"message": "Marked as read"}


@router.put("/read-all")
async def mark_all_read(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = get_effective_roles(current_user)
    visible = await db["notifications"].find({}).to_list(1000)
    ids = [n["id"] for n in visible if _visible_to(n, current_user)]
    await db["notifications"].update_many(
        {"id": {"$in": ids}},
        {"$addToSet": {"read_by": current_user["id"]}},
    )
    return {"message": "All notifications marked as read"}
