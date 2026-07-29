import asyncio
import os
import uuid

import pytest


@pytest.fixture
def integration_enabled() -> bool:
    return os.getenv("RUN_INTEGRATION") == "1"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_health_and_ready_endpoints(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    health = await api_client.get("/healthz")
    assert health.status_code == 200
    ready = await api_client.get("/readyz")
    assert ready.status_code in {200, 503}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_product_crud_flow(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    headers = {"Authorization": "Bearer dev-admin-token"}
    sku = f"TEST-CRUD-{uuid.uuid4().hex[:8].upper()}"
    create = await api_client.post(
        "/v1/products",
        headers=headers,
        json={
            "sku": sku,
            "name": "Test Shoe",
            "category_slug": "footwear",
            "price_cents": 9999,
            "status": "active",
        },
    )
    assert create.status_code == 201
    product = create.json()
    etag = create.headers["ETag"]

    get_resp = await api_client.get(
        f"/v1/products/{product['id']}",
        headers={"Cache-Control": "no-cache"},
    )
    assert get_resp.status_code == 200

    patch_resp = await api_client.patch(
        f"/v1/products/{product['id']}",
        headers={**headers, "If-Match": etag},
        json={"price_cents": 10999},
    )
    assert patch_resp.status_code == 200

    delete_resp = await api_client.delete(
        f"/v1/products/{product['id']}",
        headers={**headers, "If-Match": patch_resp.headers["ETag"]},
    )
    assert delete_resp.status_code == 204


@pytest.mark.integration
@pytest.mark.asyncio
async def test_invalid_uuid_returns_problem_json(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    response = await api_client.get("/v1/products/not-a-uuid")
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_empty_patch_rejected(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    headers = {"Authorization": "Bearer dev-admin-token"}
    sku = f"TEST-EMPTY-{uuid.uuid4().hex[:8].upper()}"
    create = await api_client.post(
        "/v1/products",
        headers=headers,
        json={
            "sku": sku,
            "name": "Patch Test",
            "category_slug": "footwear",
            "price_cents": 5000,
            "status": "active",
        },
    )
    assert create.status_code == 201
    product_id = create.json()["id"]
    etag = create.headers["ETag"]
    patch = await api_client.patch(
        f"/v1/products/{product_id}",
        headers={**headers, "If-Match": etag},
        json={},
    )
    assert patch.status_code == 400


@pytest.mark.integration
@pytest.mark.asyncio
async def test_idempotent_create_replay(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    idem_key = f"integration-idem-{uuid.uuid4().hex}"
    headers = {
        "Authorization": "Bearer dev-admin-token",
        "Idempotency-Key": idem_key,
    }
    payload = {
        "sku": f"TEST-IDEM-{uuid.uuid4().hex[:8].upper()}",
        "name": "Idempotent Product",
        "category_slug": "footwear",
        "price_cents": 4500,
        "status": "active",
    }
    first = await api_client.post("/v1/products", headers=headers, json=payload)
    second = await api_client.post("/v1/products", headers=headers, json=payload)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_list_products_with_no_cache(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    response = await api_client.get(
        "/v1/products",
        headers={"Cache-Control": "no-cache"},
        params={"limit": 5},
    )
    assert response.status_code == 200
    assert "items" in response.json()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_list_pagination_second_page(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    headers = {"Authorization": "Bearer dev-admin-token"}
    for index in range(2):
        sku = f"TEST-PAGE-{uuid.uuid4().hex[:8].upper()}"
        create = await api_client.post(
            "/v1/products",
            headers=headers,
            json={
                "sku": sku,
                "name": f"Pagination Product {index}",
                "category_slug": "footwear",
                "price_cents": 1000 + index,
                "status": "active",
            },
        )
        assert create.status_code == 201

    first_page = await api_client.get("/v1/products", params={"limit": 1, "sort": "price_asc"})
    assert first_page.status_code == 200
    body = first_page.json()
    assert "next_cursor" in body
    second_page = await api_client.get(
        "/v1/products",
        params={"limit": 1, "sort": "price_asc", "cursor": body["next_cursor"]},
    )
    assert second_page.status_code == 200
    assert second_page.json()["items"][0]["id"] != body["items"][0]["id"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_concurrent_idempotent_create_replay(integration_enabled: bool, api_client) -> None:
    if not integration_enabled:
        pytest.skip("set RUN_INTEGRATION=1 with services running")

    idem_key = f"integration-concurrent-{uuid.uuid4().hex}"
    headers = {
        "Authorization": "Bearer dev-admin-token",
        "Idempotency-Key": idem_key,
    }
    payload = {
        "sku": f"TEST-CONC-{uuid.uuid4().hex[:8].upper()}",
        "name": "Concurrent Idempotent Product",
        "category_slug": "footwear",
        "price_cents": 4500,
        "status": "active",
    }

    first, second = await asyncio.gather(
        api_client.post("/v1/products", headers=headers, json=payload),
        api_client.post("/v1/products", headers=headers, json=payload),
    )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
