"""Owner vs staff roles inside one shop."""

from tests.conftest import signup


def _add_staff(client, owner: dict, email: str = "bilal@example.com"):
    return client.post(
        "/api/team",
        headers=owner["headers"],
        json={"email": email, "full_name": "Bilal (staff)", "password": "staff-pass-123"},
    )


def _login(client, email: str, password: str) -> dict:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    data = response.json()
    data["headers"] = {"Authorization": f"Bearer {data['access_token']}"}
    return data


def test_owner_adds_staff_and_staff_can_log_in(client):
    owner = signup(client, "ayesha@example.com", "Ayesha Boutique")
    assert _add_staff(client, owner).status_code == 201
    staff = _login(client, "bilal@example.com", "staff-pass-123")
    assert staff["role"] == "staff"
    assert staff["business_id"] == owner["business_id"]
    team = client.get("/api/team", headers=owner["headers"]).json()
    assert [(m["email"], m["role"]) for m in team] == [
        ("ayesha@example.com", "owner"),
        ("bilal@example.com", "staff"),
    ]


def test_staff_can_manage_products_but_not_the_team(client):
    owner = signup(client, "ayesha@example.com", "Ayesha Boutique")
    _add_staff(client, owner)
    staff = _login(client, "bilal@example.com", "staff-pass-123")

    created = client.post(
        "/api/products",
        headers=staff["headers"],
        json={"sku": "S1", "name": "Shawl", "cost_price": "500", "sale_price": "800"},
    )
    assert created.status_code == 201
    assert client.get("/api/team", headers=staff["headers"]).status_code == 403
    assert _add_staff(client, staff, "someone@example.com").status_code == 403


def test_removed_staff_loses_access_even_with_old_token(client, admin_engine):
    owner = signup(client, "ayesha@example.com", "Ayesha Boutique")
    _add_staff(client, owner)
    staff = _login(client, "bilal@example.com", "staff-pass-123")
    assert client.get("/api/products", headers=staff["headers"]).status_code == 200

    with admin_engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM memberships WHERE role = 'staff'")
    assert client.get("/api/products", headers=staff["headers"]).status_code == 401


def test_staff_of_shop_a_sees_nothing_of_shop_b(client):
    a = signup(client, "ayesha@example.com", "Ayesha Boutique")
    b = signup(client, "haji@example.com", "Haji Bakery", "bakery_grocery")
    client.post(
        "/api/products",
        headers=b["headers"],
        json={"sku": "B1", "name": "Bread", "cost_price": "50", "sale_price": "80"},
    )
    _add_staff(client, a)
    staff = _login(client, "bilal@example.com", "staff-pass-123")
    assert client.get("/api/products", headers=staff["headers"]).json() == []


def test_one_person_in_two_shops_works_in_each_separately(client):
    a = signup(client, "ayesha@example.com", "Ayesha Boutique")
    b = signup(client, "haji@example.com", "Haji Bakery", "bakery_grocery")
    _add_staff(client, a)
    _add_staff(client, b)  # same person (same email) also works at the bakery
    for shop in (a, b):
        response = client.post(
            "/auth/login",
            json={
                "email": "bilal@example.com",
                "password": "staff-pass-123",
                "business_id": shop["business_id"],
            },
        )
        assert response.status_code == 200
        assert response.json()["business_id"] == shop["business_id"]
