import asyncio
import copy
import json
import logging
import re
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from functools import wraps
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import certifi
from motor.motor_asyncio import AsyncIOMotorClient

from app.core.config import settings

logger = logging.getLogger("eduprocure.db")


def _serialize_value(v: Any) -> Any:
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, dict):
        return {k: _serialize_value(val) for k, val in v.items()}
    if isinstance(v, list):
        return [_serialize_value(item) for item in v]
    return v


def _get_nested(doc: Dict[str, Any], path: str) -> Tuple[bool, Any]:
    parts = path.split(".")
    cur: Any = doc
    for i, part in enumerate(parts):
        if isinstance(cur, dict):
            if part not in cur:
                return False, None
            cur = cur[part]
        elif isinstance(cur, list):
            # Support Mongo-style array of dicts traversal
            rest = ".".join(parts[i:])
            values = []
            found = False
            for elem in cur:
                if isinstance(elem, dict):
                    ok, val = _get_nested(elem, rest)
                    if ok:
                        found = True
                        values.append(val)
            return found, values
        else:
            return False, None
    return True, cur


def _set_nested(doc: Dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur = doc
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = copy.deepcopy(value)


def _unset_nested(doc: Dict[str, Any], path: str) -> None:
    parts = path.split(".")
    cur = doc
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            return
        cur = cur[part]
    cur.pop(parts[-1], None)


def _match_condition(val: Any, exists: bool, cond: Any) -> bool:
    if isinstance(cond, dict) and any(k.startswith("$") for k in cond.keys()):
        for op, target in cond.items():
            if op == "$exists":
                if bool(exists) != bool(target):
                    return False
            elif op == "$eq":
                if isinstance(val, list):
                    if target not in val:
                        return False
                elif val != target:
                    return False
            elif op == "$ne":
                if isinstance(val, list):
                    if target in val:
                        return False
                elif val == target:
                    return False
            elif op == "$in":
                if isinstance(val, list):
                    if not any(item in target for item in val):
                        return False
                elif val not in target:
                    return False
            elif op == "$nin":
                if isinstance(val, list):
                    if any(item in target for item in val):
                        return False
                elif val in target:
                    return False
            elif op in ("$gt", "$gte", "$lt", "$lte"):
                if val is None:
                    return False
                try:
                    if op == "$gt" and not (val > target):
                        return False
                    if op == "$gte" and not (val >= target):
                        return False
                    if op == "$lt" and not (val < target):
                        return False
                    if op == "$lte" and not (val <= target):
                        return False
                except TypeError:
                    return False
            elif op == "$regex":
                flags = re.IGNORECASE if "i" in cond.get("$options", "") else 0
                pattern = re.compile(target, flags) if isinstance(target, str) else target
                if isinstance(val, list):
                    if not any(isinstance(x, str) and pattern.search(x) for x in val):
                        return False
                elif not (isinstance(val, str) and pattern.search(val)):
                    return False
            elif op == "$options":
                continue
            elif op == "$not":
                if _match_condition(val, exists, target):
                    return False
            elif op == "$elemMatch":
                if not isinstance(val, list):
                    return False
                if not any(isinstance(el, dict) and _match_doc(el, target) for el in val):
                    return False
        return True

    if isinstance(val, list) and not isinstance(cond, list):
        return cond in val
    return val == cond


def _match_doc(doc: Dict[str, Any], filt: Optional[Dict[str, Any]]) -> bool:
    if not filt:
        return True
    for k, v in filt.items():
        if k == "$or":
            if not any(_match_doc(doc, sub) for sub in v):
                return False
        elif k == "$and":
            if not all(_match_doc(doc, sub) for sub in v):
                return False
        elif k == "$nor":
            if any(_match_doc(doc, sub) for sub in v):
                return False
        else:
            exists, val = _get_nested(doc, k)
            if not _match_condition(val, exists, v):
                return False
    return True


class InsertOneResult:
    def __init__(self, inserted_id: str):
        self.inserted_id = inserted_id


class InsertManyResult:
    def __init__(self, inserted_ids: List[str]):
        self.inserted_ids = inserted_ids


class UpdateResult:
    def __init__(self, matched_count: int, modified_count: int, upserted_id: Optional[str] = None):
        self.matched_count = matched_count
        self.modified_count = modified_count
        self.upserted_id = upserted_id


class DeleteResult:
    def __init__(self, deleted_count: int):
        self.deleted_count = deleted_count


class LocalCursor:
    def __init__(self, docs: List[Dict[str, Any]], projection: Optional[Dict[str, int]] = None):
        self._docs = docs
        self._projection = projection
        self._sort_spec: List[Tuple[str, int]] = []
        self._skip = 0
        self._limit: Optional[int] = None

    def sort(self, key_or_list: Union[str, List[Tuple[str, int]]], direction: int = 1) -> "LocalCursor":
        if isinstance(key_or_list, str):
            self._sort_spec = [(key_or_list, direction)]
        else:
            self._sort_spec = list(key_or_list)
        return self

    def skip(self, n: int) -> "LocalCursor":
        self._skip = max(0, n)
        return self

    def limit(self, n: int) -> "LocalCursor":
        self._limit = n if n > 0 else None
        return self

    def _apply(self) -> List[Dict[str, Any]]:
        docs = [copy.deepcopy(d) for d in self._docs]
        for field, direction in reversed(self._sort_spec):
            reverse = direction < 0
            docs.sort(
                key=lambda d: (
                    _get_nested(d, field)[1] is None,
                    str(_get_nested(d, field)[1]) if not isinstance(_get_nested(d, field)[1], (int, float)) else _get_nested(d, field)[1],
                ),
                reverse=reverse,
            )
        if self._skip:
            docs = docs[self._skip :]
        if self._limit is not None:
            docs = docs[: self._limit]
        if self._projection:
            include_fields = {k for k, v in self._projection.items() if v}
            exclude_fields = {k for k, v in self._projection.items() if not v}
            projected = []
            for d in docs:
                if include_fields:
                    nd = {k: d[k] for k in include_fields if k in d}
                    if "_id" in d and "_id" not in exclude_fields:
                        nd["_id"] = d["_id"]
                    projected.append(nd)
                else:
                    for k in exclude_fields:
                        d.pop(k, None)
                    projected.append(d)
            docs = projected
        return docs

    async def to_list(self, length: Optional[int] = None) -> List[Dict[str, Any]]:
        res = self._apply()
        if length is not None and length >= 0:
            return res[:length]
        return res

    def __aiter__(self):
        self._iter_list = self._apply()
        self._iter_idx = 0
        return self

    async def __anext__(self) -> Dict[str, Any]:
        if self._iter_idx >= len(self._iter_list):
            raise StopAsyncIteration
        item = self._iter_list[self._iter_idx]
        self._iter_idx += 1
        return item


class LocalMongoCollection:
    def __init__(self, name: str, data_dir: Path):
        self.name = name
        self._file = data_dir / f"{name}.json"
        self._lock = asyncio.Lock()
        self._docs: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if self._file.exists():
            try:
                raw = json.loads(self._file.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self._docs = raw
            except Exception:
                self._docs = []

    def _save(self) -> None:
        tmp = self._file.with_suffix(".tmp")
        tmp.write_text(json.dumps(_serialize_value(self._docs), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._file)

    async def create_index(self, *args, **kwargs) -> str:
        return f"idx_{self.name}"

    def find(self, filt: Optional[Dict[str, Any]] = None, projection: Optional[Dict[str, int]] = None) -> LocalCursor:
        matched = [d for d in self._docs if _match_doc(d, filt)]
        return LocalCursor(matched, projection)

    async def find_one(
        self,
        filt: Optional[Dict[str, Any]] = None,
        projection: Optional[Dict[str, int]] = None,
        sort: Optional[List[Tuple[str, int]]] = None,
    ) -> Optional[Dict[str, Any]]:
        cursor = self.find(filt, projection)
        if sort:
            cursor.sort(sort)
        res = await cursor.limit(1).to_list(1)
        return res[0] if res else None

    async def count_documents(self, filt: Optional[Dict[str, Any]] = None) -> int:
        return sum(1 for d in self._docs if _match_doc(d, filt))

    async def insert_one(self, doc: Dict[str, Any]) -> InsertOneResult:
        async with self._lock:
            new_doc = copy.deepcopy(_serialize_value(doc))
            if "_id" not in new_doc:
                new_doc["_id"] = uuid.uuid4().hex[:24]
            else:
                new_doc["_id"] = str(new_doc["_id"])
            self._docs.append(new_doc)
            self._save()
            return InsertOneResult(new_doc["_id"])

    async def insert_many(self, docs: List[Dict[str, Any]]) -> InsertManyResult:
        async with self._lock:
            ids: List[str] = []
            for doc in docs:
                new_doc = copy.deepcopy(_serialize_value(doc))
                if "_id" not in new_doc:
                    new_doc["_id"] = uuid.uuid4().hex[:24]
                else:
                    new_doc["_id"] = str(new_doc["_id"])
                self._docs.append(new_doc)
                ids.append(new_doc["_id"])
            self._save()
            return InsertManyResult(ids)

    def _apply_update(self, doc: Dict[str, Any], update: Dict[str, Any]) -> None:
        ser = _serialize_value(update)
        if not any(k.startswith("$") for k in ser.keys()):
            old_id = doc.get("_id")
            doc.clear()
            doc.update(ser)
            if old_id is not None:
                doc["_id"] = old_id
            return
        for op, payload in ser.items():
            if op == "$set":
                for k, v in payload.items():
                    _set_nested(doc, k, v)
            elif op == "$unset":
                for k in payload.keys():
                    _unset_nested(doc, k)
            elif op == "$inc":
                for k, v in payload.items():
                    _, cur = _get_nested(doc, k)
                    _set_nested(doc, k, (cur or 0) + v)
            elif op == "$push":
                for k, v in payload.items():
                    _, cur = _get_nested(doc, k)
                    arr = list(cur) if isinstance(cur, list) else []
                    if isinstance(v, dict) and "$each" in v:
                        arr.extend(copy.deepcopy(v["$each"]))
                    else:
                        arr.append(copy.deepcopy(v))
                    _set_nested(doc, k, arr)
            elif op == "$addToSet":
                for k, v in payload.items():
                    _, cur = _get_nested(doc, k)
                    arr = list(cur) if isinstance(cur, list) else []
                    if v not in arr:
                        arr.append(copy.deepcopy(v))
                    _set_nested(doc, k, arr)
            elif op == "$pull":
                for k, v in payload.items():
                    _, cur = _get_nested(doc, k)
                    if isinstance(cur, list):
                        if isinstance(v, dict):
                            arr = [x for x in cur if not (isinstance(x, dict) and _match_doc(x, v))]
                        else:
                            arr = [x for x in cur if x != v]
                        _set_nested(doc, k, arr)

    async def update_one(self, filt: Dict[str, Any], update: Dict[str, Any], upsert: bool = False) -> UpdateResult:
        async with self._lock:
            for d in self._docs:
                if _match_doc(d, filt):
                    self._apply_update(d, update)
                    self._save()
                    return UpdateResult(1, 1)
            if upsert:
                new_doc: Dict[str, Any] = {}
                for k, v in filt.items():
                    if not k.startswith("$") and not isinstance(v, dict):
                        _set_nested(new_doc, k, v)
                self._apply_update(new_doc, update)
                if "_id" not in new_doc:
                    new_doc["_id"] = uuid.uuid4().hex[:24]
                self._docs.append(new_doc)
                self._save()
                return UpdateResult(0, 0, upserted_id=new_doc["_id"])
            return UpdateResult(0, 0)

    async def update_many(self, filt: Dict[str, Any], update: Dict[str, Any]) -> UpdateResult:
        async with self._lock:
            count = 0
            for d in self._docs:
                if _match_doc(d, filt):
                    self._apply_update(d, update)
                    count += 1
            if count:
                self._save()
            return UpdateResult(count, count)

    async def delete_one(self, filt: Dict[str, Any]) -> DeleteResult:
        async with self._lock:
            for i, d in enumerate(self._docs):
                if _match_doc(d, filt):
                    self._docs.pop(i)
                    self._save()
                    return DeleteResult(1)
            return DeleteResult(0)

    async def delete_many(self, filt: Dict[str, Any]) -> DeleteResult:
        async with self._lock:
            before = len(self._docs)
            self._docs = [d for d in self._docs if not _match_doc(d, filt)]
            deleted = before - len(self._docs)
            if deleted:
                self._save()
            return DeleteResult(deleted)


class LocalMongoDatabase:
    def __init__(self, data_dir: str):
        self._dir = Path(data_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._collections: Dict[str, LocalMongoCollection] = {}

    def __getitem__(self, name: str) -> LocalMongoCollection:
        if name not in self._collections:
            self._collections[name] = LocalMongoCollection(name, self._dir)
        return self._collections[name]

    def __getattr__(self, name: str) -> LocalMongoCollection:
        return self[name]


class DatabaseManager:
    def __init__(self):
        self.client: Optional[AsyncIOMotorClient] = None
        self.db: Any = None
        self.backend_mode: str = "uninitialized"

    async def connect(self) -> None:
        mode = settings.DB_MODE.lower()
        if mode == "sql":
            from app.core.sql_database import SQLDatabase

            database = SQLDatabase(settings.DATABASE_URL)
            await database.initialize()
            self.db = database
            self.backend_mode = "sql"
            logger.info("Connected to SQL database")
            return
        if mode in ("auto", "mongo"):
            uri = (settings.MONGO_URI or "").strip()
            is_srv_or_tls = (
                uri.startswith("mongodb+srv://")
                or "mongodb.net" in uri
                or "tls=true" in uri.lower()
                or "ssl=true" in uri.lower()
            )
            timeout_ms = (
                settings.MONGO_TIMEOUT_MS
                if (mode == "mongo" or is_srv_or_tls)
                else 2000
            )
            client_kwargs: Dict[str, Any] = {
                "serverSelectionTimeoutMS": timeout_ms,
                "connectTimeoutMS": timeout_ms,
            }
            if is_srv_or_tls:
                client_kwargs["tls"] = True
                client_kwargs["tlsCAFile"] = certifi.where()
                if settings.MONGO_TLS_INSECURE:
                    client_kwargs["tlsAllowInvalidCertificates"] = True

            try:
                client = AsyncIOMotorClient(uri, **client_kwargs)
                await client.admin.command("ping")
                self.client = client
                self.db = client[settings.MONGO_DB_NAME]
                self.backend_mode = "mongodb"
                logger.info("Connected to MongoDB (%s)", settings.MONGO_DB_NAME)
                return
            except Exception as exc:
                err_text = str(exc)
                if "TLSV1_ALERT_INTERNAL_ERROR" in err_text or "SSL handshake failed" in err_text:
                    logger.error(
                        "MongoDB Atlas TLS handshake failed (%s). "
                        "If running on Render/cloud, verify that your deployment's outbound IPs (or 0.0.0.0/0) "
                        "are allowed in MongoDB Atlas -> Network Access, that the cluster is active (not paused), "
                        "and consider pinning Python 3.12 (via .python-version or PYTHON_VERSION=3.12.8).",
                        err_text,
                    )
                else:
                    logger.warning("MongoDB connection failed (%s): %s", mode, err_text)
                if mode == "mongo":
                    raise
        self.db = LocalMongoDatabase(settings.DATA_DIR)
        self.backend_mode = "local_persistent_json"

    async def close(self) -> None:
        if self.client is not None:
            self.client.close()
        if self.db is not None and hasattr(self.db, "close"):
            await self.db.close()


db_manager = DatabaseManager()


def get_db() -> Any:
    if db_manager.db is None:
        raise RuntimeError("Database is not initialized")
    return db_manager.db


@asynccontextmanager
async def transaction_scope(database: Any):
    """Use a database transaction when the configured adapter supports one."""
    transaction = getattr(database, "transaction", None)
    if transaction is None:
        yield
        return
    async with transaction():
        yield


def transactional(func):
    """Wrap an async write route in the configured database transaction."""
    @wraps(func)
    async def wrapped(*args: Any, **kwargs: Any):
        async with transaction_scope(get_db()):
            return await func(*args, **kwargs)
    return wrapped
