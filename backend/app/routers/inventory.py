import math
from decimal import Decimal
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db, transactional
from app.core.security import (
    enforce_segregation_of_duties,
    get_current_user,
    get_effective_roles,
    is_pure_requester,
    require_roles,
)
from app.core.validation import (
    check_idempotency,
    dec,
    dec_num,
    list_uom_master,
    parse_quantity,
    resolve_uom,
    save_idempotency,
    school_today,
    validate_meaningful_text,
)

router = APIRouter(prefix="/api/inventory", tags=["Inventory & Stores"])


class StoreCreate(BaseModel):
    code: str
    name: str
    store_type: str = "Central"
    department_id: Optional[str] = ""
    department_name: Optional[str] = ""
    location: str
    manager_id: Optional[str] = ""
    manager_name: Optional[str] = ""


class ItemCreate(BaseModel):
    name: str
    category: str
    item_type: str = "Consumable"
    unit_of_measurement: str = "Nos"
    purchase_uom: Optional[str] = None
    uom_conversion_factor: float = 1.0
    description: Optional[str] = ""
    reorder_level: float = 10.0
    min_stock: float = 5.0
    max_stock: float = 100.0
    suggested_reorder_qty: float = 25.0
    unit_cost: float = 0.0
    hsn_sac_code: Optional[str] = ""
    default_store_id: Optional[str] = None
    is_stockable: bool = True
    force_create_duplicate: bool = False


class StockMovementCreate(BaseModel):
    item_id: str
    store_id: str
    quantity: Any
    unit_cost: Optional[float] = None
    reference_type: str = "Manual"
    reference_id: str = ""
    department_name: Optional[str] = ""
    issued_to_name: Optional[str] = ""
    is_returnable: bool = False
    expected_return_date: Optional[str] = None
    remarks: str
    idempotency_key: Optional[str] = None


class StockTransferCreate(BaseModel):
    item_id: str
    from_store_id: str
    to_store_id: str
    quantity: Any
    remarks: str
    idempotency_key: Optional[str] = None


class StockReturnCreate(BaseModel):
    item_id: str
    store_id: str
    quantity: Any
    condition: str = "Good"  # Good, Damaged
    reference_issue_id: Optional[str] = ""
    returned_by: str
    remarks: str
    idempotency_key: Optional[str] = None


class StockAdjustmentRequest(BaseModel):
    item_id: str
    store_id: str
    physical_qty: Any
    reason: str
    verification_id: Optional[str] = ""


class PhysicalVerificationCreate(BaseModel):
    store_id: str
    remarks: Optional[str] = ""
    counts: List[Dict[str, Any]]


def _recompute_item_totals(item: Dict[str, Any]) -> Dict[str, Any]:
    balances = item.get("store_balances") or {}
    on_hand = sum((dec(b.get("on_hand", 0)) for b in balances.values()), Decimal("0"))
    reserved = sum((dec(b.get("reserved", 0)) for b in balances.values()), Decimal("0"))
    quarantine = sum((dec(b.get("quarantine", 0)) for b in balances.values()), Decimal("0"))
    damaged = sum((dec(b.get("damaged", 0)) for b in balances.values()), Decimal("0"))
    available = on_hand - reserved - quarantine
    if available < Decimal("0"):
        available = Decimal("0")
    unit_cost = dec(item.get("unit_cost", 0))
    item["on_hand_qty"] = dec_num(on_hand, 3)
    item["reserved_qty"] = dec_num(reserved, 3)
    item["quarantine_qty"] = dec_num(quarantine, 3)
    item["damaged_qty"] = dec_num(damaged, 3)
    item["available_qty"] = dec_num(available, 3)
    item["total_valuation"] = dec_num(on_hand * unit_cost, 2)
    return item


def compute_store_available(bal: Optional[Dict[str, Any]]) -> Decimal:
    if not bal:
        return Decimal("0")
    on_hand = dec(bal.get("on_hand", 0))
    reserved = dec(bal.get("reserved", 0))
    quarantine = dec(bal.get("quarantine", 0))
    if on_hand < 0 or reserved < 0 or quarantine < 0 or (reserved + quarantine) > on_hand:
        raise HTTPException(
            status_code=409,
            detail="Inventory balance integrity error detected (negative or over-allocated store balance).",
        )
    return on_hand - reserved - quarantine


async def authorized_store_ids(db: Any, user: Dict[str, Any]) -> Optional[set]:
    """Return this store manager's assigned store IDs, or None for a global inventory role."""
    roles = set(get_effective_roles(user))
    if roles.intersection({"System Administrator", "Management/Admin"}):
        return None
    if "Store Manager" not in roles:
        return None
    assigned = set(user.get("store_ids") or []) | set(user.get("managed_store_ids") or [])
    stores = await db["store_locations"].find({"manager_id": user.get("id"), "is_active": {"$ne": False}}).to_list(100)
    assigned.update(store.get("id") for store in stores if store.get("id"))
    return assigned


async def require_store_access(db: Any, user: Dict[str, Any], store_id: str) -> None:
    if is_pure_requester(user):
        raise HTTPException(status_code=403, detail="Requester accounts cannot perform store operations")
    if not store_id or not store_id.strip():
        raise HTTPException(status_code=400, detail="A store location is required")
    store = await db["store_locations"].find_one({"id": store_id, "is_active": {"$ne": False}})
    if not store:
        raise HTTPException(status_code=404, detail="Active store location not found")
    scope = await authorized_store_ids(db, user)
    if scope is not None and store_id not in scope:
        raise HTTPException(status_code=403, detail="This store is outside your assigned store scope")


async def post_stock_ledger(
    item_id: str,
    store_id: str,
    txn_type: str,
    qty_delta: Any,
    actor: Dict[str, Any],
    reference_type: str,
    reference_id: str,
    remarks: str = "",
    unit_cost: Optional[float] = None,
    extra: Optional[Dict[str, Any]] = None,
    skip_store_role_check: bool = False,
) -> Dict[str, Any]:
    db = get_db()
    delta = dec(qty_delta)
    if unit_cost is not None and (not math.isfinite(unit_cost) or unit_cost < 0):
        raise HTTPException(status_code=400, detail="Unit cost must be finite and non-negative")
    if not skip_store_role_check:
        await require_store_access(db, actor, store_id)
    item = await db["inventory_items"].find_one({"id": item_id})
    if not item:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")

    balances = dict(item.get("store_balances") or {})
    bal_raw = dict(balances.get(store_id) or {"on_hand": 0, "reserved": 0, "quarantine": 0, "damaged": 0})
    on_hand = dec(bal_raw.get("on_hand", 0))
    reserved = dec(bal_raw.get("reserved", 0))
    quarantine = dec(bal_raw.get("quarantine", 0))
    damaged = dec(bal_raw.get("damaged", 0))

    if txn_type in ("OPENING_STOCK", "STOCK_IN", "GRN_ACCEPT", "TRANSFER_IN", "RETURN_GOOD", "ADJUSTMENT", "ISSUE_REVERSAL"):
        new_on_hand = on_hand + delta
        if new_on_hand < Decimal("0"):
            raise HTTPException(status_code=400, detail="Insufficient stock for adjustment")
        if new_on_hand < (reserved + quarantine):
            raise HTTPException(status_code=409, detail="Stock reduction would violate active reservations or quarantine")
        on_hand = new_on_hand
    elif txn_type in ("STOCK_OUT", "TRANSFER_OUT"):
        qty_out = abs(delta)
        consume_reserved = dec((extra or {}).get("consume_reserved", 0))
        if consume_reserved > Decimal("0"):
            if consume_reserved > reserved:
                raise HTTPException(status_code=409, detail=f"Reserved balance ({reserved}) is less than handover quantity ({consume_reserved})")
            if on_hand < qty_out:
                raise HTTPException(status_code=409, detail=f"On-hand stock ({on_hand}) is insufficient for handover ({qty_out})")
            reserved = reserved - consume_reserved
        else:
            avail = compute_store_available(bal_raw)
            if avail < qty_out:
                raise HTTPException(
                    status_code=409,
                    detail=f"Insufficient available stock in store {store_id}: available {dec_num(avail)}, requested {dec_num(qty_out)}",
                )
        on_hand = on_hand - qty_out
    elif txn_type == "RESERVE":
        qty_res = abs(delta)
        avail = compute_store_available(bal_raw)
        if avail < qty_res:
            raise HTTPException(status_code=409, detail=f"Insufficient available stock to reserve: {dec_num(avail)} available")
        reserved = reserved + qty_res
    elif txn_type == "RELEASE_RESERVE":
        qty_rel = abs(delta)
        if qty_rel > reserved:
            raise HTTPException(status_code=409, detail=f"Cannot release {dec_num(qty_rel)}; only {dec_num(reserved)} reserved in store {store_id}")
        reserved = reserved - qty_rel
    elif txn_type == "QUARANTINE_IN":
        quarantine = quarantine + abs(delta)
    elif txn_type == "QUARANTINE_OUT":
        qty_q = abs(delta)
        if qty_q > quarantine:
            raise HTTPException(status_code=409, detail="Insufficient quarantined stock")
        quarantine = quarantine - qty_q
    elif txn_type == "RETURN_DAMAGED":
        # §5.5 invariant: damaged return increases physical on-hand AND blocked/quarantine, NOT usable available.
        qty_dmg = abs(delta)
        on_hand = on_hand + qty_dmg
        quarantine = quarantine + qty_dmg
        damaged = damaged + qty_dmg
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported stock transaction type '{txn_type}'")

    new_bal = {
        "on_hand": dec_num(on_hand, 3),
        "reserved": dec_num(reserved, 3),
        "quarantine": dec_num(quarantine, 3),
        "damaged": dec_num(damaged, 3),
    }
    balances[store_id] = new_bal
    item["store_balances"] = balances
    if unit_cost is not None and unit_cost > 0:
        item["unit_cost"] = float(unit_cost)
    _recompute_item_totals(item)

    current_version = int(item.get("version", 0))
    version_filter = {"version": current_version} if "version" in item else {"version": {"$exists": False}}
    balance_write = await db["inventory_items"].update_one(
        {"id": item_id, **version_filter},
        {
            "$set": {
                "store_balances": item["store_balances"],
                "on_hand_qty": item["on_hand_qty"],
                "reserved_qty": item["reserved_qty"],
                "quarantine_qty": item["quarantine_qty"],
                "damaged_qty": item["damaged_qty"],
                "available_qty": item["available_qty"],
                "unit_cost": item.get("unit_cost", 0),
                "total_valuation": item["total_valuation"],
                "updated_at": utc_now_iso(),
            },
            "$inc": {"version": 1},
        },
    )
    if balance_write.matched_count != 1:
        raise HTTPException(status_code=409, detail="Inventory changed during this operation. Refresh availability and try again.")

    txn_id = await next_sequence_code("STK", include_year=True, pad=5)
    txn_doc = {
        "id": txn_id,
        "txn_number": txn_id,
        "timestamp": utc_now_iso(),
        "item_id": item_id,
        "item_code": item["item_code"],
        "item_name": item["name"],
        "unit_of_measurement": item.get("unit_of_measurement", "Nos"),
        "store_id": store_id,
        "txn_type": txn_type,
        "quantity": dec_num(delta, 3),
        "unit_cost": unit_cost if unit_cost is not None else item.get("unit_cost", 0),
        "balance_after_store_on_hand": new_bal["on_hand"],
        "balance_after_store_reserved": new_bal["reserved"],
        "balance_after_store_quarantine": new_bal["quarantine"],
        "balance_after_store_available": dec_num(on_hand - reserved - quarantine, 3),
        "balance_after_total_available": item["available_qty"],
        "reference_type": reference_type,
        "reference_id": reference_id,
        "remarks": remarks,
        "performed_by_id": actor["id"],
        "performed_by_name": actor["full_name"],
        **(extra or {}),
    }
    await db["stock_transactions"].insert_one(txn_doc)

    if item.get("is_stockable", True) and item["available_qty"] <= float(item.get("reorder_level", 0)):
        await create_notification(
            title=f"Low Stock Alert: {item['name']}",
            message=f"{item['item_code']} ({item['name']}) available stock is {item['available_qty']} {item['unit_of_measurement']} (Reorder level: {item.get('reorder_level', 0)}).",
            category="Inventory",
            severity="warning",
            target_roles=["Store Manager", "Procurement Officer"],
            entity_type="InventoryItem",
            entity_id=item_id,
            action_url="/inventory",
        )

    return txn_doc


@router.get("/uoms")
async def get_uoms(current_user: Dict[str, Any] = Depends(get_current_user)):
    return list_uom_master()


@router.get("/stores")
async def list_stores(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    if is_pure_requester(current_user):
        return []
    scope = await authorized_store_ids(db, current_user)
    if scope == set():
        return []
    filt = {} if scope is None else {"id": {"$in": list(scope)}}
    docs = await db["store_locations"].find(filt).sort("name", 1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/stores")
@transactional
async def create_store(
    payload: StoreCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    roles = set(get_effective_roles(current_user))
    if "Store Manager" in roles and not roles.intersection({"System Administrator", "Management/Admin"}) and payload.manager_id not in (None, "", current_user["id"]):
        raise HTTPException(status_code=403, detail="A store manager cannot assign a store to another manager")
    dup = await db["store_locations"].find_one({"code": payload.code.strip().upper()})
    if dup:
        raise HTTPException(status_code=409, detail="Store code already exists")
    store_id = f"STR-{payload.code.strip().upper()}"
    doc = {
        "id": store_id,
        "code": payload.code.strip().upper(),
        "name": validate_meaningful_text(payload.name, "Store name", required=True, max_length=120),
        "store_type": payload.store_type,
        "department_id": payload.department_id or "",
        "department_name": payload.department_name or "",
        "location": validate_meaningful_text(payload.location, "Store location", required=True, max_length=200),
        "manager_id": payload.manager_id or current_user["id"],
        "manager_name": payload.manager_name or current_user["full_name"],
        "is_active": True,
        "created_at": utc_now_iso(),
    }
    await db["store_locations"].insert_one(doc)
    await log_audit(current_user, "STORE_CREATED", "Inventory", "StoreLocation", store_id, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.get("/items")
async def list_items(
    category: Optional[str] = Query(None),
    low_stock_only: bool = Query(False),
    search: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    db = get_db()
    items = await db["inventory_items"].find({}).sort("name", 1).to_list(500)
    requester_view = is_pure_requester(current_user)
    if requester_view:
        result = []
        as_of = utc_now_iso()
        term = (search or "").strip().casefold()
        for item in items:
            if not item.get("is_active", True):
                continue
            if category and item.get("category") != category:
                continue
            if term and all(
                term not in str(item.get(key, "")).casefold()
                for key in ("name", "item_code", "category", "description")
            ):
                continue
            # Qualitative availability only — never leak exact qty, reorder threshold, reserved, quarantine, or valuation
            if not item.get("is_stockable", True) or item.get("item_type") == "Service":
                availability = "Not Applicable"
            else:
                result_copy = dict(item)
                _recompute_item_totals(result_copy)
                store_balances = item.get("store_balances") or {}
                if store_balances:
                    total_avail = sum(
                        (compute_store_available(bal) for bal in store_balances.values()),
                        Decimal("0"),
                    )
                else:
                    total_avail = dec(result_copy.get("available_qty", 0))
                if total_avail <= 0:
                    availability = "Currently Unavailable"
                else:
                    availability = "Available"
            uom_entry = resolve_uom(item.get("unit_of_measurement", "Nos"))
            result.append({
                "id": item.get("id"),
                "item_code": item.get("item_code"),
                "name": item.get("name"),
                "category": item.get("category"),
                "item_type": item.get("item_type"),
                "unit_of_measurement": uom_entry["code"],
                "uom_scale": uom_entry["scale"],
                "uom_min": float(uom_entry["min"]),
                "uom_step": float(uom_entry["step"]),
                "uom_max": float(uom_entry["max"]),
                "description": item.get("description", ""),
                "is_stockable": bool(item.get("is_stockable", True)),
                "availability": availability,
                "availability_as_of": as_of,
            })
        return result

    store_scope = await authorized_store_ids(db, current_user)
    if store_scope is not None:
        scoped_items = []
        for item in items:
            copy_item = dict(item)
            copy_item["store_balances"] = {
                sid: bal for sid, bal in (copy_item.get("store_balances") or {}).items() if sid in store_scope
            }
            scoped_items.append(copy_item)
        items = scoped_items

    open_pos = await db["purchase_orders"].find(
        {"status": {"$in": ["Approved", "Issued", "Vendor Acknowledged", "Partially Delivered"]}}
    ).to_list(500)
    incoming_by_item: Dict[str, Decimal] = {}
    for po in open_pos:
        for line in po.get("items", []):
            iid = line.get("item_id")
            if iid:
                rem = max(Decimal("0"), dec(line.get("quantity", 0)) - dec(line.get("received_qty", 0)))
                incoming_by_item[iid] = incoming_by_item.get(iid, Decimal("0")) + rem

    open_prs = await db["purchase_requisitions"].find(
        {"status": {"$in": ["Draft", "Submitted", "Approved", "RFQ Created"]}}
    ).to_list(500)
    open_pr_by_item: Dict[str, Decimal] = {}
    for pr in open_prs:
        for line in pr.get("items", []):
            iid = line.get("item_id")
            if iid:
                open_pr_by_item[iid] = open_pr_by_item.get(iid, Decimal("0")) + dec(line.get("quantity", 0))

    result = []
    term = (search or "").strip().casefold()
    for it in items:
        it.pop("_id", None)
        _recompute_item_totals(it)
        inc_po = incoming_by_item.get(it["id"], Decimal("0"))
        inc_pr = open_pr_by_item.get(it["id"], Decimal("0"))
        inv_pos = dec(it["on_hand_qty"]) + inc_po - dec(it["reserved_qty"]) - dec(it["quarantine_qty"])
        reorder_lvl = dec(it.get("reorder_level", 0))
        needs_replenish = bool(it.get("is_stockable", True) and inv_pos <= reorder_lvl)
        suggested_qty = Decimal("0")
        if needs_replenish and inc_pr == Decimal("0"):
            suggested_qty = max(
                dec(it.get("suggested_reorder_qty", 0)),
                dec(it.get("max_stock", reorder_lvl * 2)) - inv_pos,
            )
        it["incoming_po_qty"] = dec_num(inc_po, 3)
        it["open_pr_qty"] = dec_num(inc_pr, 3)
        it["inventory_position"] = dec_num(inv_pos, 3)
        it["is_low_stock"] = bool(it.get("is_stockable", True) and dec(it["available_qty"]) <= reorder_lvl)
        it["needs_replenishment"] = needs_replenish
        it["recommended_reorder_qty"] = dec_num(suggested_qty, 3)

        if category and it.get("category") != category:
            continue
        if low_stock_only and not it["is_low_stock"]:
            continue
        if term and all(term not in str(it.get(key, "")).casefold() for key in ("name", "item_code", "category")):
            continue
        result.append(it)
    return result


@router.post("/items")
@transactional
async def create_item(
    payload: ItemCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "Procurement Officer", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    clean_name = validate_meaningful_text(payload.name, "Item name", required=True, max_length=200)
    clean_cat = validate_meaningful_text(payload.category, "Category", required=True, max_length=100)
    uom = resolve_uom(payload.unit_of_measurement)
    numeric_values = (
        payload.uom_conversion_factor, payload.reorder_level, payload.min_stock,
        payload.max_stock, payload.suggested_reorder_qty, payload.unit_cost,
    )
    if not all(math.isfinite(value) for value in numeric_values):
        raise HTTPException(status_code=400, detail="Inventory item numeric values must be finite")
    if payload.unit_cost < 0:
        raise HTTPException(status_code=400, detail="Unit cost must be non-negative")
    norm = clean_name.casefold()
    existing_all = await db["inventory_items"].find({}).to_list(500)
    if not payload.force_create_duplicate:
        for ex in existing_all:
            if ex.get("name", "").strip().casefold() == norm:
                raise HTTPException(
                    status_code=409,
                    detail=f"Duplicate item guard: '{ex['name']}' ({ex['item_code']}) already exists in Item Master.",
                )

    item_code = await next_sequence_code("ITM", include_year=False, pad=5)
    stores = await db["store_locations"].find({}).to_list(20)
    default_store = payload.default_store_id or (stores[0]["id"] if stores else "STR-CENTRAL")
    await require_store_access(db, current_user, default_store)

    doc = {
        "id": item_code,
        "item_code": item_code,
        "name": clean_name,
        "category": clean_cat,
        "item_type": payload.item_type,
        "unit_of_measurement": uom["code"],
        "purchase_uom": payload.purchase_uom or uom["code"],
        "uom_conversion_factor": payload.uom_conversion_factor,
        "description": payload.description or "",
        "reorder_level": payload.reorder_level,
        "min_stock": payload.min_stock,
        "max_stock": payload.max_stock,
        "suggested_reorder_qty": payload.suggested_reorder_qty,
        "unit_cost": payload.unit_cost,
        "hsn_sac_code": payload.hsn_sac_code or "",
        "default_store_id": default_store,
        "is_stockable": payload.is_stockable,
        "store_balances": {default_store: {"on_hand": 0.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0}},
        "on_hand_qty": 0.0,
        "reserved_qty": 0.0,
        "quarantine_qty": 0.0,
        "damaged_qty": 0.0,
        "available_qty": 0.0,
        "total_valuation": 0.0,
        "is_active": True,
        "version": 0,
        "created_at": utc_now_iso(),
        "created_by": current_user["full_name"],
    }
    await db["inventory_items"].insert_one(doc)
    await log_audit(current_user, "ITEM_CREATED", "Inventory", "InventoryItem", item_code, new_value=doc)
    doc.pop("_id", None)
    return doc


@router.get("/transactions")
async def list_stock_transactions(
    item_id: Optional[str] = Query(None),
    store_id: Optional[str] = Query(None),
    limit: int = Query(150, le=500),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if is_pure_requester(current_user):
        raise HTTPException(status_code=403, detail="Stock ledger access is restricted")
    db = get_db()
    store_scope = await authorized_store_ids(db, current_user)
    if store_scope == set():
        raise HTTPException(status_code=403, detail="Stock ledger access is restricted")
    filt: Dict[str, Any] = {}
    if item_id:
        filt["item_id"] = item_id
    if store_id:
        await require_store_access(db, current_user, store_id)
        filt["store_id"] = store_id
    elif store_scope is not None:
        filt["store_id"] = {"$in": list(store_scope)}
    docs = await db["stock_transactions"].find(filt).sort("timestamp", -1).limit(limit).to_list(limit)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/stock-in")
@transactional
async def stock_in(
    payload: StockMovementCreate,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="stock_in",
        resource_id=payload.item_id, idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached
    item = await db["inventory_items"].find_one({"id": payload.item_id})
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    qty = parse_quantity(payload.quantity, item.get("unit_of_measurement", "Nos"), field_label="Stock-in quantity")
    remarks = validate_meaningful_text(payload.remarks, "Remarks", required=True, max_length=1000)
    txn_type = "OPENING_STOCK" if payload.reference_type == "Opening" else "STOCK_IN"
    txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.store_id,
        txn_type=txn_type,
        qty_delta=qty,
        actor=current_user,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id or "MANUAL-IN",
        remarks=remarks,
        unit_cost=payload.unit_cost,
    )
    await log_audit(current_user, txn_type, "Inventory", "InventoryItem", payload.item_id, new_value=txn, reason=remarks)
    txn.pop("_id", None)
    await save_idempotency(
        db, actor_id=current_user["id"], action="stock_in",
        resource_id=payload.item_id, idempotency_key=idem_key, payload=payload.model_dump(), response=txn,
    )
    return txn


@router.post("/stock-out")
@transactional
async def stock_out(
    payload: StockMovementCreate,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="stock_out",
        resource_id=payload.item_id, idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached
    item = await db["inventory_items"].find_one({"id": payload.item_id})
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    uom_code = item.get("unit_of_measurement", "Nos")
    qty = parse_quantity(payload.quantity, uom_code, field_label="Issue quantity")
    remarks = validate_meaningful_text(payload.remarks, "Remarks", required=True, max_length=1000)
    issue_id = await next_sequence_code("ISS", include_year=True, pad=5)
    txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.store_id,
        txn_type="STOCK_OUT",
        qty_delta=-qty,
        actor=current_user,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id or issue_id,
        remarks=remarks,
        extra={
            "issue_id": issue_id,
            "department_name": payload.department_name or "",
            "issued_to_name": payload.issued_to_name or "",
            "is_returnable": payload.is_returnable,
            "expected_return_date": payload.expected_return_date,
        },
    )
    qty_num = dec_num(qty, 3)
    await db["stock_issues"].insert_one({
        "id": issue_id,
        "issue_number": issue_id,
        "item_id": payload.item_id,
        "item_name": txn["item_name"],
        "store_id": payload.store_id,
        "unit_of_measurement": uom_code,
        "quantity": qty_num,
        "effective_issued_qty": qty_num,
        "returned_qty": 0.0,
        "is_returnable": payload.is_returnable,
        "expected_return_date": payload.expected_return_date,
        "department_name": payload.department_name or "",
        "issued_to_name": payload.issued_to_name or "",
        "reference_type": payload.reference_type,
        "reference_id": payload.reference_id or "",
        "status": "Pending Return" if payload.is_returnable else "Issued",
        "receipt_status": "Awaiting Acknowledgement" if payload.reference_type == "Requirement" else "Legacy — Unverified",
        "acknowledged_qty": 0.0,
        "pending_ack_qty": qty_num if payload.reference_type == "Requirement" else 0.0,
        "disputed_qty": 0.0,
        "issued_by": current_user["full_name"],
        "issued_by_id": current_user["id"],
        "issued_at": utc_now_iso(),
        "version": 1,
    })
    await log_audit(current_user, "STOCK_OUT", "Inventory", "StockIssue", issue_id, new_value=txn, reason=remarks)
    txn.pop("_id", None)
    await save_idempotency(
        db, actor_id=current_user["id"], action="stock_out",
        resource_id=payload.item_id, idempotency_key=idem_key, payload=payload.model_dump(), response=txn,
    )
    return txn


@router.post("/transfer")
@transactional
async def transfer_stock(
    payload: StockTransferCreate,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    if payload.from_store_id == payload.to_store_id:
        raise HTTPException(status_code=400, detail="Source and destination stores must differ")
    db = get_db()
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="transfer",
        resource_id=payload.item_id, idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached
    item = await db["inventory_items"].find_one({"id": payload.item_id})
    if not item:
        raise HTTPException(status_code=404, detail="Inventory item not found")
    qty = parse_quantity(payload.quantity, item.get("unit_of_measurement", "Nos"), field_label="Transfer quantity")
    remarks = validate_meaningful_text(payload.remarks, "Remarks", required=True, max_length=1000)
    await require_store_access(db, current_user, payload.from_store_id)
    await require_store_access(db, current_user, payload.to_store_id)
    trf_id = await next_sequence_code("TRF", include_year=True, pad=5)
    out_txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.from_store_id,
        txn_type="TRANSFER_OUT",
        qty_delta=-qty,
        actor=current_user,
        reference_type="StockTransfer",
        reference_id=trf_id,
        remarks=f"Transfer to {payload.to_store_id}: {remarks}",
    )
    in_txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.to_store_id,
        txn_type="TRANSFER_IN",
        qty_delta=qty,
        actor=current_user,
        reference_type="StockTransfer",
        reference_id=trf_id,
        remarks=f"Transfer from {payload.from_store_id}: {remarks}",
    )
    await log_audit(
        current_user, "STOCK_TRANSFER", "Inventory", "StockTransfer", trf_id,
        new_value={"qty": dec_num(qty, 3), "from": payload.from_store_id, "to": payload.to_store_id},
        reason=remarks,
    )
    resp = {"transfer_id": trf_id, "out_txn": out_txn["id"], "in_txn": in_txn["id"]}
    await save_idempotency(
        db, actor_id=current_user["id"], action="transfer",
        resource_id=payload.item_id, idempotency_key=idem_key, payload=payload.model_dump(), response=resp,
    )
    return resp


@router.get("/issues")
async def list_stock_issues(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = set(get_effective_roles(current_user))
    today_iso = school_today().isoformat()

    def _enrich_issue(issue: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(issue)
        out.pop("_id", None)
        eff_qty = dec(out.get("effective_issued_qty", out.get("quantity", 0)))
        ret_qty = dec(out.get("returned_qty", 0))
        out["remaining_returnable_qty"] = dec_num(max(Decimal("0"), eff_qty - ret_qty), 3) if out.get("is_returnable") else 0.0
        due = out.get("expected_return_date")
        out["is_overdue"] = bool(
            out.get("is_returnable")
            and due
            and out["remaining_returnable_qty"] > 0
            and str(due)[:10] < today_iso
        )
        return out

    if is_pure_requester(current_user):
        uid = current_user["id"]
        own_req_ids = [r["id"] for r in await db["requirements"].find({"requester_id": uid}).to_list(1000)]
        docs = await db["stock_issues"].find({"$or": [
            {"issued_to_id": uid},
            {"alternate_recipient_id": uid},
            {"reference_type": "Requirement", "reference_id": {"$in": own_req_ids}},
        ]}).sort("issued_at", -1).to_list(200)
        allowed_fields = {
            "id", "issue_number", "item_id", "item_name", "unit_of_measurement", "quantity",
            "effective_issued_qty", "returned_qty", "remaining_returnable_qty", "is_returnable",
            "expected_return_date", "is_overdue", "department_name", "issued_to_name",
            "issued_to_id", "alternate_recipient_id", "alternate_recipient_name",
            "reference_type", "reference_id", "requirement_line_id", "status",
            "receipt_status", "acknowledged_qty", "pending_ack_qty", "disputed_qty",
            "issued_at", "handover_condition", "receipt_ref",
        }
        return [
            {k: v for k, v in _enrich_issue(issue).items() if k in allowed_fields}
            for issue in docs
        ]
    if not roles.intersection({"Store Manager", "System Administrator", "Management/Admin", "Principal"}):
        raise HTTPException(status_code=403, detail="Issue register access is restricted")
    store_scope = await authorized_store_ids(db, current_user)
    filt = {} if store_scope is None else {"store_id": {"$in": list(store_scope)}}
    docs = await db["stock_issues"].find(filt).sort("issued_at", -1).to_list(200)
    return [_enrich_issue(d) for d in docs]


@router.get("/returns")
async def list_stock_returns(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = set(get_effective_roles(current_user))
    if is_pure_requester(current_user):
        uid = current_user["id"]
        own_req_ids = [r["id"] for r in await db["requirements"].find({"requester_id": uid}).to_list(1000)]
        own_issues = await db["stock_issues"].find({"$or": [
            {"issued_to_id": uid},
            {"alternate_recipient_id": uid},
            {"reference_type": "Requirement", "reference_id": {"$in": own_req_ids}},
        ]}).to_list(500)
        issue_ids = {i["id"] for i in own_issues}
        docs = await db["stock_returns"].find({"reference_issue_id": {"$in": list(issue_ids)}}).sort("created_at", -1).to_list(200) if issue_ids else []
        for d in docs:
            d.pop("_id", None)
        return docs
    if not roles.intersection({"Store Manager", "System Administrator", "Management/Admin", "Principal"}):
        raise HTTPException(status_code=403, detail="Return register access is restricted")
    store_scope = await authorized_store_ids(db, current_user)
    filt = {} if store_scope is None else {"store_id": {"$in": list(store_scope)}}
    docs = await db["stock_returns"].find(filt).sort("created_at", -1).to_list(200)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/return")
@transactional
async def return_stock(
    payload: StockReturnCreate,
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    if payload.condition not in {"Good", "Damaged"}:
        raise HTTPException(status_code=400, detail="Return condition must be Good or Damaged")
    db = get_db()
    if not payload.reference_issue_id:
        raise HTTPException(status_code=400, detail="A return must reference its original issue")
    idem_key = x_idempotency_key or payload.idempotency_key
    cached = await check_idempotency(
        db, actor_id=current_user["id"], action="return_stock",
        resource_id=payload.reference_issue_id, idempotency_key=idem_key, payload=payload.model_dump(),
    )
    if cached is not None:
        return cached
    issue = await db["stock_issues"].find_one({"id": payload.reference_issue_id})
    if not issue:
        raise HTTPException(status_code=404, detail="Original issue not found")
    if not issue.get("is_returnable"):
        raise HTTPException(status_code=400, detail="Only returnable issues can be returned")
    await require_store_access(db, current_user, issue.get("store_id", ""))
    if issue.get("item_id") != payload.item_id or issue.get("store_id") != payload.store_id:
        raise HTTPException(status_code=400, detail="Return item and store must match the original issue")

    uom_code = issue.get("unit_of_measurement", "Nos")
    qty = parse_quantity(payload.quantity, uom_code, field_label="Return quantity")
    remarks = validate_meaningful_text(payload.remarks, "Return remarks", required=True, max_length=1000)
    returned_by = validate_meaningful_text(payload.returned_by, "Returned by", required=True, max_length=120)

    eff_issued = dec(issue.get("effective_issued_qty", issue.get("quantity", 0)))
    already_ret = dec(issue.get("returned_qty", 0))
    remaining = eff_issued - already_ret
    if qty > remaining:
        raise HTTPException(
            status_code=409,
            detail=f"Return quantity ({dec_num(qty, 3)}) exceeds remaining returnable quantity ({dec_num(remaining, 3)})",
        )

    ret_id = await next_sequence_code("RET", include_year=True, pad=5)
    txn_type = "RETURN_GOOD" if payload.condition == "Good" else "RETURN_DAMAGED"
    txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.store_id,
        txn_type=txn_type,
        qty_delta=qty,
        actor=current_user,
        reference_type="StockReturn",
        reference_id=payload.reference_issue_id,
        remarks=f"Return {ret_id} by {returned_by} ({payload.condition}): {remarks}",
        extra={"return_id": ret_id, "issue_id": payload.reference_issue_id, "condition": payload.condition},
    )
    new_ret = already_ret + qty
    status = "Returned" if new_ret >= eff_issued else "Partially Returned"
    now = utc_now_iso()
    await db["stock_issues"].update_one(
        {"id": payload.reference_issue_id},
        {"$set": {"returned_qty": dec_num(new_ret, 3), "status": status, "last_returned_at": now}, "$inc": {"version": 1}},
    )
    return_doc = {
        "id": ret_id,
        "return_number": ret_id,
        "reference_issue_id": payload.reference_issue_id,
        "requirement_id": issue.get("reference_id") if issue.get("reference_type") == "Requirement" else None,
        "requirement_line_id": issue.get("requirement_line_id"),
        "item_id": payload.item_id,
        "item_name": issue.get("item_name"),
        "store_id": payload.store_id,
        "unit_of_measurement": uom_code,
        "quantity": dec_num(qty, 3),
        "condition": payload.condition,
        "returned_by": returned_by,
        "received_by_id": current_user["id"],
        "received_by_name": current_user["full_name"],
        "remarks": remarks,
        "ledger_txn_id": txn["id"],
        "created_at": now,
    }
    await db["stock_returns"].insert_one(return_doc)
    await log_audit(current_user, txn_type, "Inventory", "StockReturn", ret_id, new_value=return_doc, reason=remarks)
    txn.pop("_id", None)
    txn["return_id"] = ret_id
    txn["remaining_returnable_qty"] = dec_num(eff_issued - new_ret, 3)
    await save_idempotency(
        db, actor_id=current_user["id"], action="return_stock",
        resource_id=payload.reference_issue_id, idempotency_key=idem_key, payload=payload.model_dump(), response=txn,
    )
    return txn


@router.get("/adjustments")
async def list_adjustments(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = set(get_effective_roles(current_user))
    if is_pure_requester(current_user) or not roles.intersection({"Store Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"}):
        raise HTTPException(status_code=403, detail="Stock adjustments are restricted to authorized inventory roles")
    store_scope = await authorized_store_ids(db, current_user)
    filt = {} if store_scope is None else {"store_id": {"$in": list(store_scope)}}
    docs = await db["stock_adjustments"].find(filt).sort("created_at", -1).to_list(200)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/adjustments")
@transactional
async def request_stock_adjustment(
    payload: StockAdjustmentRequest,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    await require_store_access(db, current_user, payload.store_id)
    item = await db["inventory_items"].find_one({"id": payload.item_id})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    phys = parse_quantity(payload.physical_qty, item.get("unit_of_measurement", "Nos"), allow_zero=True, field_label="Physical quantity")
    reason = validate_meaningful_text(payload.reason, "Adjustment reason", required=True, max_length=1000)
    bal = (item.get("store_balances") or {}).get(payload.store_id) or {}
    system_qty = dec(bal.get("on_hand", 0))
    variance = phys - system_qty
    adj_id = await next_sequence_code("ADJ", include_year=True, pad=4)
    doc = {
        "id": adj_id,
        "adjustment_number": adj_id,
        "item_id": payload.item_id,
        "item_code": item["item_code"],
        "item_name": item["name"],
        "unit_of_measurement": item.get("unit_of_measurement", "Nos"),
        "store_id": payload.store_id,
        "system_qty": dec_num(system_qty, 3),
        "physical_qty": dec_num(phys, 3),
        "variance_qty": dec_num(variance, 3),
        "variance_value": dec_num(variance * dec(item.get("unit_cost", 0)), 2),
        "reason": reason,
        "verification_id": payload.verification_id or "",
        "status": "Pending Approval",
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "approved_by": None,
        "approved_at": None,
    }
    await db["stock_adjustments"].insert_one(doc)
    await log_audit(current_user, "STOCK_ADJ_REQUESTED", "Inventory", "StockAdjustment", adj_id, new_value=doc, reason=reason)
    await create_notification(
        title=f"Stock Adjustment Pending Approval: {adj_id}",
        message=f"Variance of {dec_num(variance, 3)} units on {item['name']} requires Finance/Management approval.",
        category="Inventory",
        severity="warning",
        target_roles=["Finance Officer", "Management/Admin", "Principal"],
        entity_type="StockAdjustment",
        entity_id=adj_id,
        action_url="/inventory",
    )
    doc.pop("_id", None)
    return doc


@router.put("/adjustments/{adj_id}/approve")
@transactional
async def approve_stock_adjustment(
    adj_id: str,
    decision: str = Query("Approved"),
    remarks: str = Query("Reviewed and approved"),
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Management/Admin", "Principal", "System Administrator"])),
):
    db = get_db()
    if decision not in {"Approved", "Rejected"}:
        raise HTTPException(status_code=400, detail="Decision must be Approved or Rejected")
    adj = await db["stock_adjustments"].find_one({"id": adj_id})
    if not adj:
        raise HTTPException(status_code=404, detail="Stock adjustment not found")
    if adj["status"] != "Pending Approval":
        raise HTTPException(status_code=400, detail="Adjustment already processed")
    await enforce_segregation_of_duties(current_user, adj["requested_by_id"], "approve", "StockAdjustment", adj_id)

    if decision == "Approved":
        await post_stock_ledger(
            item_id=adj["item_id"],
            store_id=adj["store_id"],
            txn_type="ADJUSTMENT",
            qty_delta=adj["variance_qty"],
            actor=current_user,
            reference_type="StockAdjustment",
            reference_id=adj_id,
            remarks=f"Approved adjustment: {adj['reason']} | {remarks}",
        )
    await db["stock_adjustments"].update_one(
        {"id": adj_id},
        {
            "$set": {
                "status": decision,
                "approved_by": current_user["full_name"],
                "approved_by_id": current_user["id"],
                "approved_at": utc_now_iso(),
                "approval_remarks": remarks,
            }
        },
    )
    await log_audit(current_user, f"STOCK_ADJ_{decision.upper()}", "Inventory", "StockAdjustment", adj_id, previous_value="Pending Approval", new_value=decision, reason=remarks)
    updated = await db["stock_adjustments"].find_one({"id": adj_id})
    updated.pop("_id", None)
    return updated


@router.get("/physical-verifications")
async def list_physical_verifications(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = set(get_effective_roles(current_user))
    if is_pure_requester(current_user) or not roles.intersection({"Store Manager", "Finance Officer", "Principal", "Management/Admin", "System Administrator"}):
        raise HTTPException(status_code=403, detail="Physical verification records are restricted to authorized inventory roles")
    store_scope = await authorized_store_ids(db, current_user)
    filt = {} if store_scope is None else {"store_id": {"$in": list(store_scope)}}
    docs = await db["physical_verifications"].find(filt).sort("created_at", -1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/physical-verifications")
@transactional
async def create_physical_verification(
    payload: PhysicalVerificationCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "Finance Officer", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    await require_store_access(db, current_user, payload.store_id)
    pv_id = await next_sequence_code("PV", include_year=True, pad=4)
    lines = []
    variance_count = 0
    for c in payload.counts:
        item = await db["inventory_items"].find_one({"id": c.get("item_id")})
        if not item:
            continue
        counted = parse_quantity(c.get("counted_qty", 0), item.get("unit_of_measurement", "Nos"), allow_zero=True, field_label="Counted quantity")
        bal = (item.get("store_balances") or {}).get(payload.store_id) or {}
        sys_qty = dec(bal.get("on_hand", 0))
        var = counted - sys_qty
        if var != Decimal("0"):
            variance_count += 1
        lines.append({
            "item_id": item["id"],
            "item_code": item["item_code"],
            "item_name": item["name"],
            "system_qty": dec_num(sys_qty, 3),
            "counted_qty": dec_num(counted, 3),
            "variance_qty": dec_num(var, 3),
            "variance_value": dec_num(var * dec(item.get("unit_cost", 0)), 2),
            "remarks": c.get("remarks", ""),
        })
    doc = {
        "id": pv_id,
        "verification_number": pv_id,
        "store_id": payload.store_id,
        "verified_by": current_user["full_name"],
        "verified_by_id": current_user["id"],
        "created_at": utc_now_iso(),
        "remarks": payload.remarks or "",
        "lines": lines,
        "variance_items_count": variance_count,
        "status": "Completed" if variance_count == 0 else "Variance Pending Adjustment",
    }
    await db["physical_verifications"].insert_one(doc)
    await log_audit(current_user, "PHYSICAL_VERIFICATION", "Inventory", "PhysicalVerification", pv_id, new_value={"items": len(lines), "variances": variance_count})
    doc.pop("_id", None)
    return doc
