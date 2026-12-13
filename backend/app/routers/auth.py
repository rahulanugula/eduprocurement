from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from app.core.audit import log_audit
from app.core.database import get_db
from app.core.security import (
    ROLE_MODULES,
    create_access_token,
    get_current_user,
    get_effective_roles,
    get_password_hash,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


class LoginRequest(BaseModel):
    email: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


def _build_user_payload(user: Dict[str, Any]) -> Dict[str, Any]:
    roles = get_effective_roles(user)
    modules = set()
    for r in roles:
        modules.update(ROLE_MODULES.get(r, []))
    clean = {k: v for k, v in user.items() if k not in ("hashed_password", "_id")}
    clean["roles"] = roles
    clean["allowed_modules"] = sorted(modules)
    return clean


@router.post("/login")
async def login(payload: LoginRequest):
    db = get_db()
    user = await db["users"].find_one({"email": payload.email.strip().lower()})
    if not user or not verify_password(payload.password, user.get("hashed_password", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if not user.get("is_active", True):
        raise HTTPException(status_code=403, detail="Account is deactivated. Contact System Administrator.")

    token = create_access_token({"sub": user["id"], "role": user["role"], "email": user["email"]})
    await log_audit(user, "USER_LOGIN", "Auth", "User", user["id"], reason="User logged into EduProcure")
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": _build_user_payload(user),
    }


@router.post("/token")
async def oauth_token(form_data: OAuth2PasswordRequestForm = Depends()):
    db = get_db()
    user = await db["users"].find_one({"email": form_data.username.strip().lower()})
    if not user or not verify_password(form_data.password, user.get("hashed_password", "")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    token = create_access_token({"sub": user["id"], "role": user["role"], "email": user["email"]})
    return {"access_token": token, "token_type": "bearer"}


@router.get("/me")
async def get_me(current_user: Dict[str, Any] = Depends(get_current_user)):
    return _build_user_payload(current_user)


@router.post("/change-password")
async def change_password(payload: ChangePasswordRequest, current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    user = await db["users"].find_one({"id": current_user["id"]})
    if not user or not verify_password(payload.current_password, user.get("hashed_password", "")):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    if len(payload.new_password) < 6:
        raise HTTPException(status_code=400, detail="New password must be at least 6 characters")
    await db["users"].update_one(
        {"id": current_user["id"]},
        {"$set": {"hashed_password": get_password_hash(payload.new_password)}},
    )
    await log_audit(current_user, "PASSWORD_CHANGED", "Auth", "User", current_user["id"])
    return {"message": "Password updated successfully"}


@router.get("/demo-accounts")
async def get_demo_accounts():
    """Returns non-sensitive list of seeded demo accounts for quick demo sign-in."""
    db = get_db()
    users = await db["users"].find({"is_demo": True}).to_list(50)
    return [
        {
            "email": u["email"],
            "full_name": u["full_name"],
            "role": u["role"],
            "department_name": u.get("department_name", ""),
            "is_demo": True,
        }
        for u in users
    ]
