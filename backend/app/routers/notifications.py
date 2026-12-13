from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException

from app.core.database import get_db
from app.core.security import get_current_user, get_effective_roles

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("")
async def list_my_notifications(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = get_effective_roles(current_user)
    uid = current_user["id"]
    all_docs = await db["notifications"].find({}).sort("created_at", -1).limit(100).to_list(100)
    visible: List[Dict[str, Any]] = []
    for n in all_docs:
        t_roles = n.get("target_roles") or []
        t_users = n.get("target_user_ids") or []
        if not t_roles and not t_users:
            match = True
        else:
            match = (uid in t_users) or any(r in t_roles for r in roles) or ("System Administrator" in roles)
        if match:
            n.pop("_id", None)
            n["is_read"] = uid in (n.get("read_by") or [])
            visible.append(n)
    return visible


@router.put("/{notif_id}/read")
async def mark_read(notif_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    n = await db["notifications"].find_one({"id": notif_id})
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")
    await db["notifications"].update_one(
        {"id": notif_id},
        {"$addToSet": {"read_by": current_user["id"]}},
    )
    return {"message": "Marked as read"}


@router.put("/read-all")
async def mark_all_read(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    await db["notifications"].update_many(
        {},
        {"$addToSet": {"read_by": current_user["id"]}},
    )
    return {"message": "All notifications marked as read"}
