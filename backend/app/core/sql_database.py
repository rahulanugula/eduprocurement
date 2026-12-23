"""SQL-backed persistence with a small document API used by the existing routes.

Records are stored as JSON values in a relational table keyed by collection and
document ID. PostgreSQL is intended for hosted deployments; SQLite is the local
default. This keeps the migration focused while moving persistence to SQL.
"""

import copy
import uuid
from contextlib import asynccontextmanager
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from sqlalchemy import BIGINT, JSON, Column, Integer, MetaData, String, Table, delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import (
    DeleteResult,
    InsertManyResult,
    InsertOneResult,
    UpdateResult,
    _get_nested,
    _match_doc,
    _serialize_value,
    _set_nested,
    _unset_nested,
)


metadata = MetaData()
records = Table(
    "eduprocure_records",
    metadata,
    Column("collection", String(100), primary_key=True),
    Column("document_id", String(100), primary_key=True),
    Column("document", JSON, nullable=False),
)
write_lock_rows = Table(
    "eduprocure_write_lock",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("counter", BIGINT, nullable=False, default=0),
)


def _normalize_url(url: str) -> str:
    url = url.strip()
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    if url.startswith("sqlite://") and not url.startswith("sqlite+aiosqlite://"):
        return "sqlite+aiosqlite://" + url[len("sqlite://") :]
    return url


class SQLCursor:
    def __init__(self, collection: "SQLCollection", filt: Optional[Dict[str, Any]] = None):
        self.collection = collection
        self.filt = filt or {}
        self.sort_spec: List[Tuple[str, int]] = []
        self.skip_count = 0
        self.limit_count: Optional[int] = None

    def sort(self, key_or_list: Union[str, List[Tuple[str, int]]], direction: int = 1) -> "SQLCursor":
        self.sort_spec = [(key_or_list, direction)] if isinstance(key_or_list, str) else list(key_or_list)
        return self

    def skip(self, count: int) -> "SQLCursor":
        self.skip_count = max(0, count)
        return self

    def limit(self, count: int) -> "SQLCursor":
        self.limit_count = count if count > 0 else None
        return self

    async def to_list(self, length: Optional[int] = None) -> List[Dict[str, Any]]:
        docs = await self.collection._all()
        docs = [doc for doc in docs if _match_doc(doc, self.filt)]
        for field, direction in reversed(self.sort_spec):
            docs.sort(
                key=lambda doc: (
                    _get_nested(doc, field)[1] is None,
                    str(_get_nested(doc, field)[1]),
                ),
                reverse=direction < 0,
            )
        docs = docs[self.skip_count :]
        if self.limit_count is not None:
            docs = docs[: self.limit_count]
        if length is not None and length >= 0:
            docs = docs[:length]
        return docs

    def __aiter__(self):
        self._iterator = None
        return self

    async def __anext__(self) -> Dict[str, Any]:
        if self._iterator is None:
            self._iterator = iter(await self.to_list())
        try:
            return next(self._iterator)
        except StopIteration:
            raise StopAsyncIteration


class SQLCollection:
    def __init__(self, database: "SQLDatabase", name: str):
        self.database = database
        self.name = name

    async def _all(self) -> List[Dict[str, Any]]:
        async with self.database.session_scope() as session:
            result = await session.execute(select(records.c.document).where(records.c.collection == self.name))
            return [copy.deepcopy(row[0]) for row in result]

    async def create_index(self, *args: Any, **kwargs: Any) -> str:
        # The compatibility API requests indexes opportunistically. The primary
        # key already indexes collection/document_id; JSON fields are queried in
        # Python to preserve the current Mongo-style route behavior.
        return f"idx_{self.name}"

    def find(self, filt: Optional[Dict[str, Any]] = None, projection: Optional[Dict[str, int]] = None) -> SQLCursor:
        # Projection is not used by the app's current routes.
        return SQLCursor(self, filt)

    async def find_one(
        self,
        filt: Optional[Dict[str, Any]] = None,
        projection: Optional[Dict[str, int]] = None,
        sort: Optional[List[Tuple[str, int]]] = None,
    ) -> Optional[Dict[str, Any]]:
        cursor = self.find(filt).limit(1)
        if sort:
            cursor.sort(sort)
        docs = await cursor.to_list(1)
        if not docs:
            return None
        doc = docs[0]
        if projection:
            included = {key for key, enabled in projection.items() if enabled}
            excluded = {key for key, enabled in projection.items() if not enabled}
            if included:
                return {key: value for key, value in doc.items() if key in included and key not in excluded}
            return {key: value for key, value in doc.items() if key not in excluded}
        return doc

    async def count_documents(self, filt: Optional[Dict[str, Any]] = None) -> int:
        return sum(1 for doc in await self._all() if _match_doc(doc, filt))

    @staticmethod
    def _document_id(doc: Dict[str, Any]) -> str:
        if doc.get("_id") is not None:
            return str(doc["_id"])
        if doc.get("id") is not None:
            return str(doc["id"])
        doc["_id"] = uuid.uuid4().hex[:24]
        return str(doc["_id"])

    async def insert_one(self, doc: Dict[str, Any]) -> InsertOneResult:
        stored = copy.deepcopy(_serialize_value(doc))
        doc_id = self._document_id(stored)
        async with self.database.write_session_scope() as session:
            await session.execute(insert(records).values(collection=self.name, document_id=doc_id, document=stored))
        return InsertOneResult(doc_id)

    async def insert_many(self, docs: List[Dict[str, Any]]) -> InsertManyResult:
        stored_docs = [copy.deepcopy(_serialize_value(doc)) for doc in docs]
        ids = [self._document_id(doc) for doc in stored_docs]
        async with self.database.write_session_scope() as session:
            if stored_docs:
                await session.execute(
                    insert(records),
                    [
                        {"collection": self.name, "document_id": doc_id, "document": doc}
                        for doc_id, doc in zip(ids, stored_docs)
                    ],
                )
        return InsertManyResult(ids)

    @staticmethod
    def _apply_update(doc: Dict[str, Any], update_doc: Dict[str, Any]) -> None:
        if not any(key.startswith("$") for key in update_doc):
            old_id = doc.get("_id")
            doc.clear()
            doc.update(copy.deepcopy(_serialize_value(update_doc)))
            if old_id is not None:
                doc["_id"] = old_id
            return
        for operation, values in update_doc.items():
            if operation == "$set":
                for key, value in values.items():
                    _set_nested(doc, key, _serialize_value(value))
            elif operation == "$unset":
                for key in values:
                    _unset_nested(doc, key)
            elif operation == "$inc":
                for key, value in values.items():
                    _, current = _get_nested(doc, key)
                    _set_nested(doc, key, (current or 0) + value)
            elif operation in ("$push", "$addToSet"):
                for key, value in values.items():
                    _, current = _get_nested(doc, key)
                    array = list(current) if isinstance(current, list) else []
                    additions = value.get("$each", []) if isinstance(value, dict) and "$each" in value else [value]
                    for item in additions:
                        if operation == "$push" or item not in array:
                            array.append(copy.deepcopy(_serialize_value(item)))
                    _set_nested(doc, key, array)
            elif operation == "$pull":
                for key, value in values.items():
                    _, current = _get_nested(doc, key)
                    if isinstance(current, list):
                        if isinstance(value, dict):
                            current = [item for item in current if not (isinstance(item, dict) and _match_doc(item, value))]
                        else:
                            current = [item for item in current if item != value]
                        _set_nested(doc, key, current)

    async def update_one(self, filt: Dict[str, Any], update_doc: Dict[str, Any], upsert: bool = False) -> UpdateResult:
        async with self.database.write_session_scope() as session:
            result = await session.execute(select(records.c.document_id, records.c.document).where(records.c.collection == self.name))
            for row in result:
                doc = row.document
                if _match_doc(doc, filt):
                    self._apply_update(doc, update_doc)
                    await session.execute(
                        update(records)
                        .where(records.c.collection == self.name, records.c.document_id == row.document_id)
                        .values(document=doc)
                    )
                    return UpdateResult(1, 1)
            if upsert:
                doc: Dict[str, Any] = {}
                for key, value in filt.items():
                    if not key.startswith("$") and not isinstance(value, dict):
                        _set_nested(doc, key, value)
                self._apply_update(doc, update_doc)
                doc_id = self._document_id(doc)
                await session.execute(insert(records).values(collection=self.name, document_id=doc_id, document=doc))
                return UpdateResult(0, 0, upserted_id=doc_id)
        return UpdateResult(0, 0)

    async def update_many(self, filt: Dict[str, Any], update_doc: Dict[str, Any]) -> UpdateResult:
        modified = 0
        async with self.database.write_session_scope() as session:
            result = await session.execute(select(records.c.document_id, records.c.document).where(records.c.collection == self.name))
            for row in result:
                doc = row.document
                if _match_doc(doc, filt):
                    self._apply_update(doc, update_doc)
                    await session.execute(
                        update(records)
                        .where(records.c.collection == self.name, records.c.document_id == row.document_id)
                        .values(document=doc)
                    )
                    modified += 1
        return UpdateResult(modified, modified)

    async def delete_one(self, filt: Dict[str, Any]) -> DeleteResult:
        async with self.database.write_session_scope() as session:
            result = await session.execute(select(records.c.document_id, records.c.document).where(records.c.collection == self.name))
            for row in result:
                if _match_doc(row.document, filt):
                    await session.execute(
                        delete(records).where(records.c.collection == self.name, records.c.document_id == row.document_id)
                    )
                    return DeleteResult(1)
        return DeleteResult(0)

    async def delete_many(self, filt: Dict[str, Any]) -> DeleteResult:
        deleted = 0
        async with self.database.write_session_scope() as session:
            result = await session.execute(select(records.c.document_id, records.c.document).where(records.c.collection == self.name))
            ids = [row.document_id for row in result if _match_doc(row.document, filt)]
            for doc_id in ids:
                await session.execute(
                    delete(records).where(records.c.collection == self.name, records.c.document_id == doc_id)
                )
            deleted = len(ids)
        return DeleteResult(deleted)


class SQLDatabase:
    def __init__(self, url: str):
        normalized = _normalize_url(url)
        if normalized.startswith("sqlite+"):
            sqlite_path = normalized.split("///", 1)[-1]
            if sqlite_path and sqlite_path != ":memory:":
                Path(sqlite_path).parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_async_engine(normalized, echo=settings.SQL_ECHO, pool_pre_ping=True)
        self.sessions = async_sessionmaker(self.engine, class_=AsyncSession, expire_on_commit=False)
        self.write_lock = __import__("asyncio").Lock()
        self._active_session: ContextVar[Optional[AsyncSession]] = ContextVar(
            f"eduprocure_sql_session_{id(self)}", default=None
        )
        self.collections: Dict[str, SQLCollection] = {}

    @asynccontextmanager
    async def session_scope(self):
        active = self._active_session.get()
        if active is not None:
            yield active
            return
        async with self.sessions() as session:
            yield session

    @asynccontextmanager
    async def write_session_scope(self):
        active = self._active_session.get()
        if active is not None:
            yield active
            return
        async with self.write_lock:
            async with self.sessions() as session, session.begin():
                await self._acquire_database_write_lock(session)
                yield session

    @asynccontextmanager
    async def transaction(self):
        active = self._active_session.get()
        if active is not None:
            yield
            return
        async with self.write_lock:
            async with self.sessions() as session, session.begin():
                await self._acquire_database_write_lock(session)
                token: Token = self._active_session.set(session)
                try:
                    yield
                finally:
                    self._active_session.reset(token)

    async def _acquire_database_write_lock(self, session: AsyncSession) -> None:
        await session.execute(
            update(write_lock_rows)
            .where(write_lock_rows.c.id == 1)
            .values(counter=write_lock_rows.c.counter + 1)
        )

    async def initialize(self) -> None:
        async with self.engine.begin() as connection:
            await connection.run_sync(metadata.create_all)
            dialect = connection.dialect.name
            if dialect == "postgresql":
                from sqlalchemy.dialects.postgresql import insert as dialect_insert
                stmt = dialect_insert(write_lock_rows).values(id=1, counter=0).on_conflict_do_nothing(index_elements=["id"])
                await connection.execute(stmt)
            elif dialect == "sqlite":
                from sqlalchemy.dialects.sqlite import insert as dialect_insert
                stmt = dialect_insert(write_lock_rows).values(id=1, counter=0).on_conflict_do_nothing(index_elements=["id"])
                await connection.execute(stmt)
            else:
                existing = await connection.execute(select(write_lock_rows.c.id).where(write_lock_rows.c.id == 1))
                if existing.first() is None:
                    await connection.execute(insert(write_lock_rows).values(id=1, counter=0))

    async def close(self) -> None:
        await self.engine.dispose()

    def __getitem__(self, name: str) -> SQLCollection:
        if name not in self.collections:
            self.collections[name] = SQLCollection(self, name)
        return self.collections[name]

    def __getattr__(self, name: str) -> SQLCollection:
        if name.startswith("__"):
            raise AttributeError(name)
        return self[name]
