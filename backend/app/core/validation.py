"""Deterministic validation, exact Decimal UOM math, school-local dates, and idempotency."""

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Iterable, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app.core.config import settings

# Canonical UOM master: code is the single canonical representation across UI, API, and DB.
UOM_MASTER: Dict[str, Dict[str, Any]] = {
    "Nos": {
        "code": "Nos",
        "display": "Nos",
        "dimension": "count",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("100000"),
        "aliases": {"nos", "no", "number of items", "pc", "pcs", "piece", "pieces", "unit", "units"},
    },
    "Ream": {
        "code": "Ream",
        "display": "Ream",
        "dimension": "count",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("10000"),
        "aliases": {"ream", "reams"},
    },
    "Box": {
        "code": "Box",
        "display": "Box",
        "dimension": "count",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("10000"),
        "aliases": {"box", "boxes"},
    },
    "Pack": {
        "code": "Pack",
        "display": "Pack",
        "dimension": "count",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("10000"),
        "aliases": {"pack", "packs", "pkt", "packet", "packets"},
    },
    "Set": {
        "code": "Set",
        "display": "Set",
        "dimension": "count",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("10000"),
        "aliases": {"set", "sets"},
    },
    "Pair": {
        "code": "Pair",
        "display": "Pair",
        "dimension": "count",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("10000"),
        "aliases": {"pair", "pairs"},
    },
    "Roll": {
        "code": "Roll",
        "display": "Roll",
        "dimension": "count",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("10000"),
        "aliases": {"roll", "rolls"},
    },
    "Job": {
        "code": "Job",
        "display": "Job",
        "dimension": "service",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("1000"),
        "aliases": {"job", "jobs"},
    },
    "Kg": {
        "code": "Kg",
        "display": "Kg",
        "dimension": "mass",
        "scale": 3,
        "min": Decimal("0.001"),
        "step": Decimal("0.001"),
        "max": Decimal("100000"),
        "aliases": {"kg", "kgs", "kilogram", "kilograms"},
    },
    "Litre": {
        "code": "Litre",
        "display": "Litre",
        "dimension": "volume",
        "scale": 3,
        "min": Decimal("0.001"),
        "step": Decimal("0.001"),
        "max": Decimal("100000"),
        "aliases": {"l", "ltr", "litre", "litres", "liter", "liters"},
    },
    "Metre": {
        "code": "Metre",
        "display": "Metre",
        "dimension": "length",
        "scale": 3,
        "min": Decimal("0.001"),
        "step": Decimal("0.001"),
        "max": Decimal("100000"),
        "aliases": {"m", "mtr", "metre", "metres", "meter", "meters"},
    },
    "Ml": {
        "code": "Ml",
        "display": "Ml",
        "dimension": "volume",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("1000000"),
        "aliases": {"ml", "millilitre", "millilitres", "milliliter", "milliliters"},
    },
    "Gm": {
        "code": "Gm",
        "display": "Gm",
        "dimension": "mass",
        "scale": 0,
        "min": Decimal("1"),
        "step": Decimal("1"),
        "max": Decimal("1000000"),
        "aliases": {"g", "gm", "gms", "gram", "grams"},
    },
}

_ALIAS_TO_UOM: Dict[str, Dict[str, Any]] = {}
for _uom in UOM_MASTER.values():
    _ALIAS_TO_UOM[_uom["code"].casefold()] = _uom
    for _alias in _uom["aliases"]:
        _ALIAS_TO_UOM[_alias.casefold()] = _uom

_CANONICAL_NUM_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

ALLOWED_UPLOAD_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".txt", ".csv", ".doc", ".docx", ".xls", ".xlsx"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def list_uom_master() -> list[Dict[str, Any]]:
    return [
        {
            "code": u["code"],
            "display": u["display"],
            "dimension": u["dimension"],
            "scale": u["scale"],
            "min": float(u["min"]),
            "step": float(u["step"]),
            "max": float(u["max"]),
        }
        for u in UOM_MASTER.values()
    ]


def resolve_uom(raw_uom: Optional[str]) -> Dict[str, Any]:
    if not isinstance(raw_uom, str):
        raise HTTPException(status_code=400, detail="Unit of measurement is required")
    cleaned = re.sub(r"\s+", " ", raw_uom).strip()
    if not cleaned or len(cleaned) > 50:
        raise HTTPException(status_code=400, detail="Unit of measurement must be a valid canonical unit")
    entry = _ALIAS_TO_UOM.get(cleaned.casefold())
    if not entry:
        allowed = ", ".join(UOM_MASTER.keys())
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported unit of measurement '{cleaned}'. Allowed units: {allowed}",
        )
    return entry


def dec(value: Any, default: str = "0") -> Decimal:
    if value is None or isinstance(value, bool):
        return Decimal(default)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise HTTPException(status_code=400, detail="Numeric value must be finite")
        return value
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid numeric value")
    if not d.is_finite():
        raise HTTPException(status_code=400, detail="Numeric value must be finite")
    return d


def dec_num(value: Decimal, scale: int = 3) -> float:
    q = Decimal(10) ** (-scale)
    return float(value.quantize(q))


def parse_quantity(
    raw: Any,
    uom_code: str,
    *,
    allow_zero: bool = False,
    field_label: str = "Quantity",
) -> Decimal:
    uom = resolve_uom(uom_code)
    if raw is None or isinstance(raw, (bool, list, dict)):
        raise HTTPException(status_code=400, detail=f"{field_label} must be a valid number")
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise HTTPException(status_code=400, detail=f"{field_label} is required")
        if "," in text or "e" in text.lower():
            raise HTTPException(
                status_code=400,
                detail=f"{field_label} must be entered as a plain decimal or whole number without commas or exponent notation",
            )
        if not _CANONICAL_NUM_RE.match(text):
            raise HTTPException(status_code=400, detail=f"{field_label} '{text}' is not a valid number")
        try:
            d = Decimal(text)
        except InvalidOperation:
            raise HTTPException(status_code=400, detail=f"{field_label} is not a valid number")
    elif isinstance(raw, (int, float, Decimal)):
        try:
            d = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            raise HTTPException(status_code=400, detail=f"{field_label} is not a valid number")
    else:
        raise HTTPException(status_code=400, detail=f"{field_label} must be a valid number")

    if not d.is_finite():
        raise HTTPException(status_code=400, detail=f"{field_label} must be finite")
    if allow_zero and d == Decimal("0"):
        return Decimal("0")
    if d <= Decimal("0"):
        raise HTTPException(status_code=400, detail=f"{field_label} must be greater than zero")

    scale = int(uom["scale"])
    exp = d.as_tuple().exponent
    actual_scale = -exp if isinstance(exp, int) and exp < 0 else 0
    if scale == 0 and d != d.to_integral_value():
        raise HTTPException(
            status_code=400,
            detail=f"{field_label} for unit '{uom['code']}' must be a whole number",
        )
    if actual_scale > scale:
        raise HTTPException(
            status_code=400,
            detail=f"{field_label} for unit '{uom['code']}' supports at most {scale} decimal place(s)",
        )
    if d < uom["min"]:
        raise HTTPException(
            status_code=400,
            detail=f"{field_label} for unit '{uom['code']}' must be at least {uom['min']}",
        )
    if d > uom["max"]:
        raise HTTPException(
            status_code=400,
            detail=f"{field_label} for unit '{uom['code']}' cannot exceed {uom['max']}",
        )
    q = Decimal(10) ** (-scale)
    return d.quantize(q)


def school_today() -> date:
    return datetime.now(ZoneInfo(settings.SCHOOL_TIMEZONE)).date()


def validate_required_by_date(raw_date: Any, max_days: Optional[int] = None) -> date:
    if not isinstance(raw_date, str) or not _ISO_DATE_RE.match(raw_date.strip()):
        raise HTTPException(status_code=400, detail="Required-by date must be in YYYY-MM-DD format")
    try:
        parsed = date.fromisoformat(raw_date.strip())
    except ValueError:
        raise HTTPException(status_code=400, detail="Required-by date is not a valid calendar date")
    today = school_today()
    if parsed < today:
        raise HTTPException(
            status_code=400,
            detail=f"Required-by date ({parsed.isoformat()}) cannot be earlier than school date ({today.isoformat()})",
        )
    horizon_days = settings.MAX_REQUIRED_BY_DAYS if max_days is None else max_days
    max_allowed = today + timedelta(days=horizon_days)
    if parsed > max_allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Required-by date cannot be more than {horizon_days} days in the future ({max_allowed.isoformat()})",
        )
    return parsed


def validate_meaningful_text(
    raw: Any,
    field_name: str,
    *,
    required: bool = True,
    max_length: int = 200,
    require_letter: bool = False,
    multiline: bool = False,
) -> str:
    if raw is None:
        cleaned = ""
    elif isinstance(raw, str):
        if multiline:
            cleaned = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
        else:
            cleaned = re.sub(r"\s+", " ", raw).strip()
    else:
        raise HTTPException(status_code=400, detail=f"{field_name} must be text")

    if not cleaned:
        if required:
            raise HTTPException(status_code=400, detail=f"{field_name} is required and cannot be blank")
        return ""
    if len(cleaned) > max_length:
        raise HTTPException(status_code=400, detail=f"{field_name} cannot exceed {max_length} characters")

    has_alnum = any(unicodedata.category(ch)[0] in ("L", "N") for ch in cleaned)
    if not has_alnum:
        raise HTTPException(status_code=400, detail=f"{field_name} must contain meaningful text")
    if require_letter and not any(unicodedata.category(ch).startswith("L") for ch in cleaned):
        raise HTTPException(status_code=400, detail=f"{field_name} must include descriptive letters")
    return cleaned


def validate_uploaded_file_bytes(filename: str, content: bytes) -> str:
    safe_name = Path(filename or "").name.replace(" ", "_")
    if not safe_name:
        raise HTTPException(status_code=400, detail="Filename is required")
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext or 'unknown'}'. Allowed: {', '.join(sorted(ALLOWED_UPLOAD_EXTENSIONS))}",
        )
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Empty (zero-byte) files cannot be uploaded")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail=f"File size exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit")

    # Signature checks to reject spoofed binary/script content
    if ext == ".pdf" and not content.lstrip().startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="File content does not match PDF signature")
    if ext == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(status_code=400, detail="File content does not match PNG signature")
    if ext in {".jpg", ".jpeg"} and not content.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=400, detail="File content does not match JPEG signature")
    return safe_name


def payload_digest(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def check_idempotency(
    db: Any,
    *,
    actor_id: str,
    action: str,
    resource_id: str,
    idempotency_key: Optional[str],
    payload: Any,
) -> Optional[Dict[str, Any]]:
    if not idempotency_key:
        return None
    key = idempotency_key.strip()
    if not key:
        return None
    digest = payload_digest(payload)
    record = await db["idempotency_records"].find_one({
        "actor_id": actor_id,
        "action": action,
        "resource_id": resource_id,
        "key": key,
    })
    if not record:
        return None
    if record.get("payload_hash") != digest:
        raise HTTPException(
            status_code=409,
            detail="Idempotency key was already used with a different request payload",
        )
    return record.get("response")


async def save_idempotency(
    db: Any,
    *,
    actor_id: str,
    action: str,
    resource_id: str,
    idempotency_key: Optional[str],
    payload: Any,
    response: Dict[str, Any],
) -> None:
    if not idempotency_key or not idempotency_key.strip():
        return
    await db["idempotency_records"].insert_one({
        "id": f"IDM-{actor_id}-{action}-{resource_id}-{idempotency_key.strip()}",
        "actor_id": actor_id,
        "action": action,
        "resource_id": resource_id,
        "key": idempotency_key.strip(),
        "payload_hash": payload_digest(payload),
        "response": response,
    })
