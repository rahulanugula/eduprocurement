import sys
from pathlib import Path
from typing import Any, Dict

import httpx
import pytest
import pytest_asyncio

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.audit import utc_now_iso
from app.core.config import settings
from app.core.database import db_manager, get_db
from app.core.security import get_password_hash
from app.main import app
from app.seed import seed_demo_data


@pytest_asyncio.fixture
async def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Run each test against an isolated SQLite DB (DB_MODE=sql) and upload root."""
    db_path = tmp_path / "eduprocure_test.sqlite3"
    upload_dir = tmp_path / "uploads"
    data_dir = tmp_path / "data"
    upload_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "DB_MODE", "sql")
    monkeypatch.setattr(settings, "DATABASE_URL", f"sqlite+aiosqlite:///{db_path.as_posix()}")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))
    monkeypatch.setattr(settings, "DATA_DIR", str(data_dir))

    if db_manager.db is not None:
        await db_manager.close()
        db_manager.db = None

    await db_manager.connect()
    await seed_demo_data()
    db = get_db()

    pw = get_password_hash("Demo@123")
    extra_users = [
        {
            "id": "USR-REQ-SCI2",
            "full_name": "Ritu Kapoor",
            "email": "requester.sci2@prakriti.edu.in",
            "hashed_password": pw,
            "role": "Requester",
            "roles": ["Requester"],
            "department_id": "DEP-SCI",
            "department_name": "Science & Laboratories",
            "designation": "Chemistry Teacher",
            "is_active": True,
            "is_demo": False,
            "created_at": utc_now_iso(),
        },
        {
            "id": "USR-REQ-IT",
            "full_name": "Karan Malhotra",
            "email": "requester.it@prakriti.edu.in",
            "hashed_password": pw,
            "role": "Requester",
            "roles": ["Requester"],
            "department_id": "DEP-IT",
            "department_name": "IT & Digital Learning",
            "designation": "Computer Teacher",
            "is_active": True,
            "is_demo": False,
            "created_at": utc_now_iso(),
        },
        {
            "id": "USR-MULTI",
            "full_name": "Dr. Meera Multi",
            "email": "multi.hod@prakriti.edu.in",
            "hashed_password": pw,
            "role": "Requester",
            "roles": ["Requester", "Department Head (HOD)"],
            "department_id": "DEP-SCI",
            "department_ids": ["DEP-SCI", "DEP-SPT"],
            "department_name": "Science & Laboratories",
            "designation": "Senior Teacher & HOD",
            "is_active": True,
            "is_demo": False,
            "created_at": utc_now_iso(),
        },
        {
            "id": "USR-HOD-IT",
            "full_name": "Arjun HOD IT",
            "email": "hod.it@prakriti.edu.in",
            "hashed_password": pw,
            "role": "Department Head (HOD)",
            "roles": ["Department Head (HOD)"],
            "department_id": "DEP-IT",
            "department_ids": ["DEP-IT"],
            "department_name": "IT & Digital Learning",
            "designation": "HOD IT",
            "is_active": True,
            "is_demo": False,
            "created_at": utc_now_iso(),
        },
        {
            "id": "USR-STR-IT",
            "full_name": "IT Store Incharge",
            "email": "store.it@prakriti.edu.in",
            "hashed_password": pw,
            "role": "Store Manager",
            "roles": ["Store Manager"],
            "department_id": "DEP-IT",
            "department_name": "IT & Digital Learning",
            "store_ids": ["STR-IT"],
            "designation": "IT Store Keeper",
            "is_active": True,
            "is_demo": False,
            "created_at": utc_now_iso(),
        },
    ]
    await db["users"].insert_many(extra_users)

    # Ensure HOD USR-HOD has explicit multi-dept assignment matching seed_demo_data (DEP-SCI, DEP-SPT)
    await db["users"].update_one(
        {"id": "USR-HOD"},
        {"$set": {"department_ids": ["DEP-SCI", "DEP-SPT"]}},
    )

    # Add synthetic divisible item (Kg), substitute item, and inactive item
    await db["inventory_items"].insert_many([
        {
            "id": "ITM-KG01",
            "item_code": "ITM-KG01",
            "name": "Copper Sulfate Crystals",
            "category": "Lab Equipment",
            "item_type": "Consumable",
            "unit_of_measurement": "Kg",
            "purchase_uom": "Kg",
            "uom_conversion_factor": 1.0,
            "reorder_level": 2.0,
            "min_stock": 1.0,
            "max_stock": 50.0,
            "suggested_reorder_qty": 10.0,
            "unit_cost": 450.0,
            "default_store_id": "STR-SCI",
            "is_stockable": True,
            "store_balances": {
                "STR-SCI": {"on_hand": 10.5, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0},
            },
            "on_hand_qty": 10.5,
            "reserved_qty": 0.0,
            "quarantine_qty": 0.0,
            "damaged_qty": 0.0,
            "available_qty": 10.5,
            "total_valuation": 4725.0,
            "is_active": True,
            "is_demo": False,
            "version": 0,
        },
        {
            "id": "ITM-SUB01",
            "item_code": "ITM-SUB01",
            "name": "Whiteboard Markers (Fine Tip)",
            "category": "Stationery & Classroom",
            "item_type": "Consumable",
            "unit_of_measurement": "Nos",
            "purchase_uom": "Nos",
            "uom_conversion_factor": 1.0,
            "reorder_level": 10.0,
            "min_stock": 5.0,
            "max_stock": 100.0,
            "suggested_reorder_qty": 30.0,
            "unit_cost": 40.0,
            "default_store_id": "STR-CENTRAL",
            "is_stockable": True,
            "store_balances": {
                "STR-CENTRAL": {"on_hand": 25.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0},
            },
            "on_hand_qty": 25.0,
            "reserved_qty": 0.0,
            "quarantine_qty": 0.0,
            "damaged_qty": 0.0,
            "available_qty": 25.0,
            "total_valuation": 1000.0,
            "is_active": True,
            "is_demo": False,
            "version": 0,
        },
        {
            "id": "ITM-INACT",
            "item_code": "ITM-INACT",
            "name": "Obsolete Chalk Box",
            "category": "Stationery & Classroom",
            "item_type": "Consumable",
            "unit_of_measurement": "Nos",
            "purchase_uom": "Nos",
            "uom_conversion_factor": 1.0,
            "reorder_level": 5.0,
            "min_stock": 0.0,
            "max_stock": 20.0,
            "suggested_reorder_qty": 10.0,
            "unit_cost": 20.0,
            "default_store_id": "STR-CENTRAL",
            "is_stockable": True,
            "store_balances": {
                "STR-CENTRAL": {"on_hand": 10.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0},
            },
            "on_hand_qty": 10.0,
            "reserved_qty": 0.0,
            "quarantine_qty": 0.0,
            "damaged_qty": 0.0,
            "available_qty": 10.0,
            "total_valuation": 200.0,
            "is_active": False,
            "is_demo": False,
            "version": 0,
        },
    ])
    await db["inventory_items"].update_one(
        {"id": "ITM-00001"},
        {"$set": {"approved_substitute_item_ids": ["ITM-SUB01"]}},
    )

    yield {"db": db, "tmp_path": tmp_path, "upload_dir": upload_dir}

    await db_manager.close()
    db_manager.db = None


@pytest_asyncio.fixture
async def client(isolated_env: Dict[str, Any]):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


async def login_headers(client: httpx.AsyncClient, email: str, password: str = "Demo@123") -> Dict[str, str]:
    resp = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, f"Login failed for {email}: {resp.text}"
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
