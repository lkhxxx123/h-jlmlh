# tests/integration/test_auth_flow.py
import pytest
import pytest_asyncio


async def test_register_login_me_flow(client):
    # register
    r = await client.post("/api/v1/auth/register", json={
        "email": "alice@example.com",
        "password": "secret-password",
        "display_name": "Alice",
    })
    assert r.status_code == 201, r.text
    tokens = r.json()
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["user"]["email"] == "alice@example.com"

    # duplicate
    r2 = await client.post("/api/v1/auth/register", json={
        "email": "alice@example.com", "password": "secret-password",
    })
    assert r2.status_code == 409

    # login
    r3 = await client.post("/api/v1/auth/login", json={
        "email": "alice@example.com", "password": "secret-password",
    })
    assert r3.status_code == 200

    # me
    r4 = await client.get("/api/v1/auth/me", headers={
        "Authorization": f"Bearer {tokens['access_token']}",
    })
    assert r4.status_code == 200
    assert r4.json()["email"] == "alice@example.com"

    # me without token
    r5 = await client.get("/api/v1/auth/me")
    assert r5.status_code == 401


async def test_refresh_flow(client):
    r = await client.post("/api/v1/auth/register", json={
        "email": "bob@example.com", "password": "secret-password",
    })
    tokens = r.json()
    r2 = await client.post("/api/v1/auth/refresh", json={
        "refresh_token": tokens["refresh_token"],
    })
    assert r2.status_code == 200
    assert r2.json()["access_token"] != tokens["access_token"]
