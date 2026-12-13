"""Tests for get_bank (api/dependencies.py), without any dependency override."""

import httpx

from banking.api.main import create_app


async def test_get_bank_serves_the_bank_created_by_the_lifespan() -> None:
    app = create_app()  # not the `app` fixture: that one overrides get_bank
    transport = httpx.ASGITransport(app=app)

    # ASGITransport doesn't run the lifespan, so the test runs it around the requests.
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as api,
    ):
        created = await api.post("/api/v1/clients", json={"name": "Ann Smith"})
        fetched = await api.get(f"/api/v1/clients/{created.json()['id']}")

    assert created.status_code == 201
    assert fetched.status_code == 200
    assert fetched.json() == created.json()
