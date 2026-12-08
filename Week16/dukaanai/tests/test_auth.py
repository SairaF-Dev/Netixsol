"""Sign-up, login and tokens."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt

from app.config import get_settings
from tests.conftest import signup


def test_signup_creates_owner_and_shop(client):
    shop = signup(client, "ayesha@example.com", "Ayesha Boutique")
    assert shop["role"] == "owner"
    me = client.get("/auth/me", headers=shop["headers"]).json()
    assert me["email"] == "ayesha@example.com"
    assert me["business_name"] == "Ayesha Boutique"
    assert me["role"] == "owner"


def test_password_is_stored_hashed(client, admin_engine):
    signup(client, "ayesha@example.com", "Ayesha Boutique")
    with admin_engine.connect() as conn:
        stored = conn.exec_driver_sql("SELECT password_hash FROM users").scalar()
    assert "secret-pass-123" not in stored
    assert stored.startswith("$2b$")  # bcrypt format


def test_duplicate_email_is_rejected_case_insensitive(client):
    signup(client, "ayesha@example.com", "Ayesha Boutique")
    response = client.post(
        "/auth/signup",
        json={
            "email": "AYESHA@example.com",
            "password": "another-pass-1",
            "full_name": "Copy",
            "business_name": "Copy shop",
            "shop_type": "other",
            "city": "Karachi",
        },
    )
    assert response.status_code == 409


def test_login_works_and_wrong_password_fails(client):
    shop = signup(client, "ayesha@example.com", "Ayesha Boutique")
    ok = client.post("/auth/login", json={"email": "Ayesha@Example.com", "password": "secret-pass-123"})
    assert ok.status_code == 200
    assert ok.json()["business_id"] == shop["business_id"]

    wrong = client.post("/auth/login", json={"email": "ayesha@example.com", "password": "wrong-password"})
    unknown = client.post("/auth/login", json={"email": "nobody@example.com", "password": "secret-pass-123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()  # same message: does not reveal which emails exist


def test_short_password_is_rejected(client):
    response = client.post(
        "/auth/signup",
        json={
            "email": "a@example.com",
            "password": "short",
            "full_name": "A",
            "business_name": "A",
            "shop_type": "other",
            "city": "Lahore",
        },
    )
    assert response.status_code == 422


def test_routes_need_a_valid_token(client):
    shop = signup(client, "ayesha@example.com", "Ayesha Boutique")
    assert client.get("/api/products").status_code == 401
    assert client.get("/api/products", headers={"Authorization": "Bearer not-a-token"}).status_code == 401

    # A token signed with a different secret (e.g. made by an attacker) is rejected.
    forged = jwt.encode(
        {"sub": str(uuid.uuid4()), "bid": shop["business_id"], "exp": datetime.now(UTC) + timedelta(hours=1)},
        "attacker-made-this-secret-up-0123456789",
        algorithm="HS256",
    )
    assert client.get("/api/products", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_expired_token_is_rejected(client):
    shop = signup(client, "ayesha@example.com", "Ayesha Boutique")
    me = client.get("/auth/me", headers=shop["headers"]).json()
    expired = jwt.encode(
        {"sub": me["user_id"], "bid": shop["business_id"], "exp": datetime.now(UTC) - timedelta(minutes=1)},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
