import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.core.audit import create_notification, log_audit, next_sequence_code, utc_now_iso
from app.core.database import get_db
from app.core.security import enforce_segregation_of_duties, get_current_user, require_roles, get_effective_roles

router = APIRouter(prefix="/api/inventory", tags=["Inventory & Stores"])


class StoreCreate(BaseModel):
    code: str
    name: str
    store_type: str = "Central"  # Central, Department, Quarantine
    department_id: Optional[str] = ""
    department_name: Optional[str] = ""
    location: str
    manager_id: Optional[str] = ""
    manager_name: Optional[str] = ""


class ItemCreate(BaseModel):
    name: str
    category: str
    item_type: str = "Consumable"  # Consumable, Returnable, Capital Asset, Service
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
    quantity: float
    unit_cost: Optional[float] = None
    reference_type: str = "Manual"
    reference_id: str = ""
    department_name: Optional[str] = ""
    issued_to_name: Optional[str] = ""
    is_returnable: bool = False
    expected_return_date: Optional[str] = None
    remarks: str


class StockTransferCreate(BaseModel):
    item_id: str
    from_store_id: str
    to_store_id: str
    quantity: float
    remarks: str


class StockReturnCreate(BaseModel):
    item_id: str
    store_id: str
    quantity: float
    condition: str = "Good"  # Good, Damaged
    reference_issue_id: Optional[str] = ""
    returned_by: str
    remarks: str


class StockAdjustmentRequest(BaseModel):
    item_id: str
    store_id: str
    physical_qty: float
    reason: str
    verification_id: Optional[str] = ""


class PhysicalVerificationCreate(BaseModel):
    store_id: str
    remarks: Optional[str] = ""
    counts: List[Dict[str, Any]]  # [{item_id, counted_qty, remarks}]


def _recompute_item_totals(item: Dict[str, Any]) -> Dict[str, Any]:
    balances = item.get("store_balances") or {}
    on_hand = sum(float(b.get("on_hand", 0)) for b in balances.values())
    reserved = sum(float(b.get("reserved", 0)) for b in balances.values())
    quarantine = sum(float(b.get("quarantine", 0)) for b in balances.values())
    damaged = sum(float(b.get("damaged", 0)) for b in balances.values())
    available = max(0.0, on_hand - reserved - quarantine)
    item["on_hand_qty"] = round(on_hand, 2)
    item["reserved_qty"] = round(reserved, 2)
    item["quarantine_qty"] = round(quarantine, 2)
    item["damaged_qty"] = round(damaged, 2)
    item["available_qty"] = round(available, 2)
    item["total_valuation"] = round(on_hand * float(item.get("unit_cost", 0)), 2)
    return item


async def post_stock_ledger(
    item_id: str,
    store_id: str,
    txn_type: str,  # OPENING_STOCK, STOCK_IN, GRN_ACCEPT, STOCK_OUT, RESERVE, RELEASE_RESERVE, TRANSFER_OUT, TRANSFER_IN, RETURN_GOOD, RETURN_DAMAGED, QUARANTINE_IN, QUARANTINE_OUT, ADJUSTMENT
    qty_delta: float,
    actor: Dict[str, Any],
    reference_type: str,
    reference_id: str,
    remarks: str = "",
    unit_cost: Optional[float] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    db = get_db()
    item = await db["inventory_items"].find_one({"id": item_id})
    if not item:
        raise HTTPException(status_code=404, detail=f"Inventory item {item_id} not found")

    balances = dict(item.get("store_balances") or {})
    bal = dict(balances.get(store_id) or {"on_hand": 0.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0})

    prev_on_hand = float(bal.get("on_hand", 0))
    if txn_type in ("OPENING_STOCK", "STOCK_IN", "GRN_ACCEPT", "TRANSFER_IN", "RETURN_GOOD", "ADJUSTMENT"):
        new_on_hand = prev_on_hand + qty_delta
        if new_on_hand < 0:
            raise HTTPException(status_code=400, detail="Insufficient stock for adjustment")
        bal["on_hand"] = round(new_on_hand, 2)
    elif txn_type in ("STOCK_OUT", "TRANSFER_OUT"):
        avail = max(0.0, prev_on_hand - float(bal.get("reserved", 0)) - float(bal.get("quarantine", 0)))
        # Allow consuming reserved stock if extra specifies consume_reserved
        consume_reserved = float((extra or {}).get("consume_reserved", 0))
        if consume_reserved > 0:
            bal["reserved"] = max(0.0, round(float(bal.get("reserved", 0)) - consume_reserved, 2))
            if prev_on_hand < abs(qty_delta):
                raise HTTPException(status_code=400, detail="On-hand stock insufficient")
        elif avail < abs(qty_delta):
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient available stock in store {store_id}: available {avail}, requested {abs(qty_delta)}",
            )
        bal["on_hand"] = round(prev_on_hand - abs(qty_delta), 2)
    elif txn_type == "RESERVE":
        avail = max(0.0, prev_on_hand - float(bal.get("reserved", 0)) - float(bal.get("quarantine", 0)))
        if avail < qty_delta:
            raise HTTPException(status_code=400, detail=f"Insufficient available stock to reserve: {avail}")
        bal["reserved"] = round(float(bal.get("reserved", 0)) + qty_delta, 2)
    elif txn_type == "RELEASE_RESERVE":
        bal["reserved"] = max(0.0, round(float(bal.get("reserved", 0)) - abs(qty_delta), 2))
    elif txn_type == "QUARANTINE_IN":
        bal["quarantine"] = round(float(bal.get("quarantine", 0)) + abs(qty_delta), 2)
    elif txn_type == "QUARANTINE_OUT":
        bal["quarantine"] = max(0.0, round(float(bal.get("quarantine", 0)) - abs(qty_delta), 2))
    elif txn_type == "RETURN_DAMAGED":
        bal["damaged"] = round(float(bal.get("damaged", 0)) + abs(qty_delta), 2)

    balances[store_id] = bal
    item["store_balances"] = balances
    if unit_cost is not None and unit_cost > 0:
        item["unit_cost"] = float(unit_cost)
    _recompute_item_totals(item)

    await db["inventory_items"].update_one(
        {"id": item_id},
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
            }
        },
    )

    txn_id = await next_sequence_code("STK", include_year=True, pad=5)
    txn_doc = {
        "id": txn_id,
        "txn_number": txn_id,
        "timestamp": utc_now_iso(),
        "item_id": item_id,
        "item_code": item["item_code"],
        "item_name": item["name"],
        "store_id": store_id,
        "txn_type": txn_type,
        "quantity": qty_delta,
        "unit_cost": unit_cost if unit_cost is not None else item.get("unit_cost", 0),
        "balance_after_store_on_hand": bal["on_hand"],
        "balance_after_total_available": item["available_qty"],
        "reference_type": reference_type,
        "reference_id": reference_id,
        "remarks": remarks,
        "performed_by_id": actor["id"],
        "performed_by_name": actor["full_name"],
        **(extra or {}),
    }
    await db["stock_transactions"].insert_one(txn_doc)

    # Trigger low-stock notification if inventory drops below reorder level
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


@router.get("/stores")
async def list_stores(current_user: Dict[str, Any] = Depends(get_current_user)):
    if "Requester" in get_effective_roles(current_user):
        return []
    db = get_db()
    docs = await db["store_locations"].find({}).sort("name", 1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/stores")
async def create_store(
    payload: StoreCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    dup = await db["store_locations"].find_one({"code": payload.code.strip().upper()})
    if dup:
        raise HTTPException(status_code=409, detail="Store code already exists")
    store_id = f"STR-{payload.code.strip().upper()}"
    doc = {
        "id": store_id,
        "code": payload.code.strip().upper(),
        "name": payload.name.strip(),
        "store_type": payload.store_type,
        "department_id": payload.department_id or "",
        "department_name": payload.department_name or "",
        "location": payload.location,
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
    requester_view = "Requester" in get_effective_roles(current_user)
    if requester_view:
        result = []
        term = (search or "").strip().casefold()
        for item in items:
            if not item.get("is_active", True):
                continue
            if category and item.get("category") != category:
                continue
            if term and all(term not in str(item.get(key, "")).casefold() for key in ("name", "item_code", "category")):
                continue
            result.append({
                "id": item.get("id"), "item_code": item.get("item_code"),
                "name": item.get("name"), "category": item.get("category"),
                "item_type": item.get("item_type"),
                "unit_of_measurement": item.get("unit_of_measurement"),
                "description": item.get("description", ""),
                "availability": "Check with Store",
            })
        return result
    # Compute open incoming PO quantities per item to enforce replenishment formula
    open_pos = await db["purchase_orders"].find(
        {"status": {"$in": ["Approved", "Issued", "Vendor Acknowledged", "Partially Delivered"]}}
    ).to_list(500)
    incoming_by_item: Dict[str, float] = {}
    for po in open_pos:
        for line in po.get("items", []):
            iid = line.get("item_id")
            if iid:
                rem = max(0.0, float(line.get("quantity", 0)) - float(line.get("received_qty", 0)))
                incoming_by_item[iid] = incoming_by_item.get(iid, 0.0) + rem

    # Also check open PRs to prevent duplicate replenishment
    open_prs = await db["purchase_requisitions"].find(
        {"status": {"$in": ["Draft", "Submitted", "Approved", "RFQ Created"]}}
    ).to_list(500)
    open_pr_by_item: Dict[str, float] = {}
    for pr in open_prs:
        for line in pr.get("items", []):
            iid = line.get("item_id")
            if iid:
                open_pr_by_item[iid] = open_pr_by_item.get(iid, 0.0) + float(line.get("quantity", 0))

    result = []
    for it in items:
        it.pop("_id", None)
        _recompute_item_totals(it)
        inc_po = round(incoming_by_item.get(it["id"], 0.0), 2)
        inc_pr = round(open_pr_by_item.get(it["id"], 0.0), 2)
        # Blueprint formula: Inventory Position = Available + Open PO - Reserved (available already subtracts reserved & quarantine)
        inv_pos = round(it["on_hand_qty"] + inc_po - it["reserved_qty"] - it["quarantine_qty"], 2)
        reorder_lvl = float(it.get("reorder_level", 0))
        needs_replenish = bool(it.get("is_stockable", True) and inv_pos <= reorder_lvl)
        suggested_qty = 0.0
        if needs_replenish and inc_pr == 0:
            suggested_qty = max(
                float(it.get("suggested_reorder_qty", 0)),
                round(float(it.get("max_stock", reorder_lvl * 2)) - inv_pos, 2),
            )
        it["incoming_po_qty"] = inc_po
        it["open_pr_qty"] = inc_pr
        it["inventory_position"] = inv_pos
        it["is_low_stock"] = bool(it.get("is_stockable", True) and it["available_qty"] <= reorder_lvl)
        it["needs_replenishment"] = needs_replenish
        it["recommended_reorder_qty"] = suggested_qty

        if category and it.get("category") != category:
            continue
        if low_stock_only and not it["is_low_stock"]:
            continue
        if search:
            s = search.lower()
            if s not in it["name"].lower() and s not in it["item_code"].lower() and s not in it.get("category", "").lower():
                continue
        result.append(it)
    return result


@router.post("/items")
async def create_item(
    payload: ItemCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "Procurement Officer", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    norm = payload.name.strip().lower()
    existing_all = await db["inventory_items"].find({}).to_list(500)
    if not payload.force_create_duplicate:
        for ex in existing_all:
            if ex.get("name", "").strip().lower() == norm:
                raise HTTPException(
                    status_code=409,
                    detail=f"Duplicate item guard: '{ex['name']}' ({ex['item_code']}) already exists in Item Master.",
                )

    item_code = await next_sequence_code("ITM", include_year=False, pad=5)
    stores = await db["store_locations"].find({}).to_list(20)
    default_store = payload.default_store_id or (stores[0]["id"] if stores else "STR-CENTRAL")

    doc = {
        "id": item_code,
        "item_code": item_code,
        "name": payload.name.strip(),
        "category": payload.category,
        "item_type": payload.item_type,
        "unit_of_measurement": payload.unit_of_measurement,
        "purchase_uom": payload.purchase_uom or payload.unit_of_measurement,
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
    if "Requester" in get_effective_roles(current_user):
        raise HTTPException(status_code=403, detail="Stock ledger access is restricted")
    db = get_db()
    filt: Dict[str, Any] = {}
    if item_id:
        filt["item_id"] = item_id
    if store_id:
        filt["store_id"] = store_id
    docs = await db["stock_transactions"].find(filt).sort("timestamp", -1).limit(limit).to_list(limit)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/stock-in")
async def stock_in(
    payload: StockMovementCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    if payload.quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be positive")
    txn_type = "OPENING_STOCK" if payload.reference_type == "Opening" else "STOCK_IN"
    txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.store_id,
        txn_type=txn_type,
        qty_delta=payload.quantity,
        actor=current_user,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id or "MANUAL-IN",
        remarks=payload.remarks,
        unit_cost=payload.unit_cost,
    )
    await log_audit(current_user, txn_type, "Inventory", "InventoryItem", payload.item_id, new_value=txn, reason=payload.remarks)
    txn.pop("_id", None)
    return txn


@router.post("/stock-out")
async def stock_out(
    payload: StockMovementCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    if payload.quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be positive")
    db = get_db()
    issue_id = await next_sequence_code("ISS", include_year=True, pad=5)
    txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.store_id,
        txn_type="STOCK_OUT",
        qty_delta=-payload.quantity,
        actor=current_user,
        reference_type=payload.reference_type,
        reference_id=payload.reference_id or issue_id,
        remarks=payload.remarks,
        extra={
            "issue_id": issue_id,
            "department_name": payload.department_name or "",
            "issued_to_name": payload.issued_to_name or "",
            "is_returnable": payload.is_returnable,
            "expected_return_date": payload.expected_return_date,
        },
    )
    await db["stock_issues"].insert_one({
        "id": issue_id,
        "issue_number": issue_id,
        "item_id": payload.item_id,
        "item_name": txn["item_name"],
        "store_id": payload.store_id,
        "quantity": payload.quantity,
        "returned_qty": 0.0,
        "is_returnable": payload.is_returnable,
        "expected_return_date": payload.expected_return_date,
        "department_name": payload.department_name or "",
        "issued_to_name": payload.issued_to_name or "",
        "reference_type": payload.reference_type,
        "reference_id": payload.reference_id or "",
        "status": "Pending Return" if payload.is_returnable else "Issued",
        "issued_by": current_user["full_name"],
        "issued_at": utc_now_iso(),
    })
    await log_audit(current_user, "STOCK_OUT", "Inventory", "StockIssue", issue_id, new_value=txn, reason=payload.remarks)
    txn.pop("_id", None)
    return txn


@router.post("/transfer")
async def transfer_stock(
    payload: StockTransferCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    if payload.from_store_id == payload.to_store_id:
        raise HTTPException(status_code=400, detail="Source and destination stores must differ")
    if payload.quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be positive")
    trf_id = await next_sequence_code("TRF", include_year=True, pad=5)
    out_txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.from_store_id,
        txn_type="TRANSFER_OUT",
        qty_delta=-payload.quantity,
        actor=current_user,
        reference_type="StockTransfer",
        reference_id=trf_id,
        remarks=f"Transfer to {payload.to_store_id}: {payload.remarks}",
    )
    in_txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.to_store_id,
        txn_type="TRANSFER_IN",
        qty_delta=payload.quantity,
        actor=current_user,
        reference_type="StockTransfer",
        reference_id=trf_id,
        remarks=f"Transfer from {payload.from_store_id}: {payload.remarks}",
    )
    await log_audit(current_user, "STOCK_TRANSFER", "Inventory", "StockTransfer", trf_id, new_value={"qty": payload.quantity, "from": payload.from_store_id, "to": payload.to_store_id}, reason=payload.remarks)
    return {"transfer_id": trf_id, "out_txn": out_txn["id"], "in_txn": in_txn["id"]}


@router.get("/issues")
async def list_stock_issues(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    roles = set(get_effective_roles(current_user))
    if "Requester" in roles and not roles.intersection({"System Administrator", "Management/Admin", "Principal"}):
        own_req_ids = [r["id"] for r in await db["requirements"].find({"requester_id": current_user["id"]}).to_list(1000)]
        docs = await db["stock_issues"].find({"$or": [
            {"issued_to_id": current_user["id"]},
            {"reference_type": "Requirement", "reference_id": {"$in": own_req_ids}},
        ]}).sort("issued_at", -1).to_list(200)
        for d in docs:
            d.pop("_id", None)
        return docs
    if not roles.intersection({"Store Manager", "System Administrator", "Management/Admin", "Principal"}):
        raise HTTPException(status_code=403, detail="Issue register access is restricted")
    docs = await db["stock_issues"].find({}).sort("issued_at", -1).to_list(200)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/return")
async def return_stock(
    payload: StockReturnCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    if payload.quantity <= 0:
        raise HTTPException(status_code=400, detail="Return quantity must be positive")
    db = get_db()
    if not payload.reference_issue_id:
        raise HTTPException(status_code=400, detail="A return must reference its original issue")
    issue = await db["stock_issues"].find_one({"id": payload.reference_issue_id})
    if not issue:
        raise HTTPException(status_code=404, detail="Original issue not found")
    if issue.get("item_id") != payload.item_id or issue.get("store_id") != payload.store_id:
        raise HTTPException(status_code=400, detail="Return item and store must match the original issue")
    remaining = float(issue.get("quantity", 0)) - float(issue.get("returned_qty", 0))
    if payload.quantity > remaining:
        raise HTTPException(status_code=400, detail="Return quantity exceeds the outstanding issued quantity")
    ret_id = await next_sequence_code("RET", include_year=True, pad=5)
    txn_type = "RETURN_GOOD" if payload.condition == "Good" else "RETURN_DAMAGED"
    txn = await post_stock_ledger(
        item_id=payload.item_id,
        store_id=payload.store_id,
        txn_type=txn_type,
        qty_delta=payload.quantity,
        actor=current_user,
        reference_type="StockReturn",
        reference_id=payload.reference_issue_id or ret_id,
        remarks=f"Returned by {payload.returned_by} ({payload.condition}): {payload.remarks}",
    )
    new_ret = float(issue.get("returned_qty", 0)) + payload.quantity
    status = "Returned" if new_ret >= float(issue.get("quantity", 0)) else "Partially Returned"
    await db["stock_issues"].update_one({"id": payload.reference_issue_id}, {"$set": {"returned_qty": new_ret, "status": status}})

    await log_audit(current_user, txn_type, "Inventory", "StockReturn", ret_id, new_value=txn, reason=payload.remarks)
    txn.pop("_id", None)
    return txn


@router.get("/adjustments")
async def list_adjustments(current_user: Dict[str, Any] = Depends(get_current_user)):
    db = get_db()
    docs = await db["stock_adjustments"].find({}).sort("created_at", -1).to_list(200)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/adjustments")
async def request_stock_adjustment(
    payload: StockAdjustmentRequest,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    item = await db["inventory_items"].find_one({"id": payload.item_id})
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    bal = (item.get("store_balances") or {}).get(payload.store_id) or {}
    system_qty = float(bal.get("on_hand", 0))
    variance = round(payload.physical_qty - system_qty, 2)
    adj_id = await next_sequence_code("ADJ", include_year=True, pad=4)
    doc = {
        "id": adj_id,
        "adjustment_number": adj_id,
        "item_id": payload.item_id,
        "item_code": item["item_code"],
        "item_name": item["name"],
        "store_id": payload.store_id,
        "system_qty": system_qty,
        "physical_qty": payload.physical_qty,
        "variance_qty": variance,
        "variance_value": round(variance * float(item.get("unit_cost", 0)), 2),
        "reason": payload.reason,
        "verification_id": payload.verification_id or "",
        "status": "Pending Approval",
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user["full_name"],
        "created_at": utc_now_iso(),
        "approved_by": None,
        "approved_at": None,
    }
    await db["stock_adjustments"].insert_one(doc)
    await log_audit(current_user, "STOCK_ADJ_REQUESTED", "Inventory", "StockAdjustment", adj_id, new_value=doc, reason=payload.reason)
    await create_notification(
        title=f"Stock Adjustment Pending Approval: {adj_id}",
        message=f"Variance of {variance} units on {item['name']} requires Finance/Management approval.",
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
async def approve_stock_adjustment(
    adj_id: str,
    decision: str = Query("Approved"),
    remarks: str = Query("Reviewed and approved"),
    current_user: Dict[str, Any] = Depends(require_roles(["Finance Officer", "Management/Admin", "Principal", "System Administrator"])),
):
    db = get_db()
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
    docs = await db["physical_verifications"].find({}).sort("created_at", -1).to_list(100)
    for d in docs:
        d.pop("_id", None)
    return docs


@router.post("/physical-verifications")
async def create_physical_verification(
    payload: PhysicalVerificationCreate,
    current_user: Dict[str, Any] = Depends(require_roles(["Store Manager", "Finance Officer", "System Administrator", "Management/Admin"])),
):
    db = get_db()
    pv_id = await next_sequence_code("PV", include_year=True, pad=4)
    lines = []
    variance_count = 0
    for c in payload.counts:
        item = await db["inventory_items"].find_one({"id": c["item_id"]})
        if not item:
            continue
        bal = (item.get("store_balances") or {}).get(payload.store_id) or {}
        sys_qty = float(bal.get("on_hand", 0))
        counted = float(c.get("counted_qty", 0))
        var = round(counted - sys_qty, 2)
        if var != 0:
            variance_count += 1
        lines.append({
            "item_id": item["id"],
            "item_code": item["item_code"],
            "item_name": item["name"],
            "system_qty": sys_qty,
            "counted_qty": counted,
            "variance_qty": var,
            "variance_value": round(var * float(item.get("unit_cost", 0)), 2),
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
