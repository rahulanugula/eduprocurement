import pytest

from tests.conftest import login_headers


@pytest.mark.asyncio
async def test_wp0_sql_fixture_health_and_seed(client, isolated_env):
    health = await client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["database_mode"] == "sql"

    req_hdrs = await login_headers(client, "requester@prakriti.edu.in")
    res = await client.get("/api/requirements", headers=req_hdrs)
    assert res.status_code == 200
    ids = {r["id"] for r in res.json()}
    # Requester only sees own requirements, never REQ-2026-00003 (DEP-IT)
    assert "REQ-2026-00003" not in ids
    assert "REQ-2026-00001" in ids


@pytest.mark.asyncio
async def test_wp0_baseline_snapshot_counts(isolated_env):
    db = isolated_env["db"]
    assert await db["requirements"].count_documents({}) == 4
    assert await db["purchase_requisitions"].count_documents({}) == 2
    assert await db["inventory_items"].count_documents({}) == 9
