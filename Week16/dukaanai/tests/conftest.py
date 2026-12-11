"""Test setup.

Tests use their OWN database (dukaanai_test), so running them never deletes your dev data.
Before the tests start we:
  1. create dukaanai_test if it does not exist,
  2. run docker/initdb/01_roles.sql in it (the limited app user + its rights),
  3. apply all migrations (tables + RLS).
Before each test, all rows are deleted so every test starts from an empty database.
"""

import os
from pathlib import Path

from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]

# Point the app at the test database BEFORE any app module is imported (settings are read once).
_dev_app = make_url(
    os.environ.get("DATABASE_URL", "postgresql+psycopg://dukaan_app:app_dev_password@localhost:5433/dukaanai")
)
_dev_admin = make_url(
    os.environ.get(
        "ADMIN_DATABASE_URL", "postgresql+psycopg://dukaan_admin:admin_dev_password@localhost:5433/dukaanai"
    )
)
TEST_DB = "dukaanai_test"
os.environ["DATABASE_URL"] = _dev_app.set(database=TEST_DB).render_as_string(hide_password=False)
os.environ["ADMIN_DATABASE_URL"] = _dev_admin.set(database=TEST_DB).render_as_string(hide_password=False)
os.environ.setdefault("JWT_SECRET", "test-secret-used-only-by-the-tests-0123456789")
# Never reach real WhatsApp or Groq from tests, whatever is in .env: tests install fakes instead.
for _name in ("WHATSAPP_TOKEN", "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN", "GROQ_API_KEY"):
    os.environ[_name] = ""
os.environ["FOLLOWUP_CHECK_MINUTES"] = "0"

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app import llm  # noqa: E402
from app.llm import Reply  # noqa: E402


def _prepare_database() -> None:
    server = create_engine(_dev_admin.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :d"), {"d": TEST_DB}):
            conn.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
    server.dispose()

    admin = create_engine(os.environ["ADMIN_DATABASE_URL"], isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        # Sent straight to the driver with no parameters, so "%I" in the SQL is not read as a placeholder.
        conn.connection.driver_connection.execute((ROOT / "docker/initdb/01_roles.sql").read_text())
    admin.dispose()

    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.upgrade(cfg, "head")


_prepare_database()


@pytest.fixture(scope="session")
def admin_engine():
    """Superuser connection: skips RLS. Only for test setup and checks, never used by the app."""
    engine = create_engine(os.environ["ADMIN_DATABASE_URL"])
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine():
    """Connection as the limited app user, exactly like the running app (RLS applies)."""
    engine = create_engine(os.environ["DATABASE_URL"])
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def empty_database(admin_engine):
    with admin_engine.begin() as conn:
        conn.execute(text("TRUNCATE users, businesses CASCADE"))  # CASCADE empties every linked table
    yield


@pytest.fixture
def load_demo(app_engine, admin_engine):
    """Load synthetic shops, then ANALYZE: right after TRUNCATE + a bulk load, Postgres still thinks
    the tables are tiny and can pick a plan that takes minutes (the dashboard test once hung)."""

    def run(shops) -> None:
        from seed.load import load

        load(app_engine, shops)
        with admin_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.execute(text("ANALYZE"))

    return run


@pytest.fixture
def client():
    from app.main import app

    return TestClient(app)


def signup(client, email: str, business_name: str, shop_type: str = "boutique") -> dict:
    """Sign up a new shop owner; returns the token response plus a ready-made auth header."""
    response = client.post(
        "/auth/signup",
        json={
            "email": email,
            "password": "secret-pass-123",
            "full_name": f"Owner of {business_name}",
            "business_name": business_name,
            "shop_type": shop_type,
            "city": "Lahore",
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    data["headers"] = {"Authorization": f"Bearer {data['access_token']}"}
    return data


def add_product(client, shop: dict, sku: str, name: str) -> dict:
    response = client.post(
        "/api/products",
        headers=shop["headers"],
        json={"sku": sku, "name": name, "cost_price": "100.00", "sale_price": "150.00", "stock_qty": 5},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def two_shops(client):
    """Shop A (boutique) and shop B (bakery), each with its own products and a customer."""
    a = signup(client, "ayesha@example.com", "Ayesha Boutique", "boutique")
    b = signup(client, "haji@example.com", "Haji Bakery", "bakery_grocery")
    a["products"] = [add_product(client, a, "LAWN-1", "Lawn suit"), add_product(client, a, "KRT-1", "Kurta")]
    b["products"] = [add_product(client, b, "BRD-1", "Bread"), add_product(client, b, "CAKE-1", "Cake")]
    for shop, name in ((a, "Sana"), (b, "Imran")):
        response = client.post("/api/customers", headers=shop["headers"], json={"name": name})
        assert response.status_code == 201
    return a, b


class FakeClient:
    """Returns the queued answers in order; an Exception in the queue is raised instead."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def generate(self, model, parts, schema):
        self.calls.append((model, parts))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        body = answer if isinstance(answer, str) else answer.model_dump_json()
        return Reply(body, input_tokens=1000, output_tokens=200)


@pytest.fixture
def fake_ai():
    def install(*answers):
        client = FakeClient(*answers)
        llm.set_client(client)
        return client

    yield install
    llm.set_client(None)


@pytest.fixture
def shop(client, admin_engine):
    """Sales agent tests: a boutique with a sized maroon kurta (stock 5, Rs 150), a trouser, a shawl."""
    s = signup(client, "noor@example.com", "Noor Test", "boutique")
    s["kurta"] = add_product(client, s, "KRT-M", "A-line Kurta – Maroon")["id"]
    s["trouser"] = add_product(client, s, "TRS-B", "Cigarette Pants – Black")["id"]
    s["shawl"] = add_product(client, s, "SHL-G", "Woollen Shawl – Grey")["id"]
    with admin_engine.begin() as conn:
        conn.execute(
            text(
                'UPDATE products SET attributes = \'{"colour": "maroon", "sizes": ["S", "M", "L"]}\' '
                "WHERE id = :k"
            ),
            {"k": s["kurta"]},
        )
        conn.execute(
            text('UPDATE products SET attributes = \'{"colour": "black"}\' WHERE id = :t'),
            {"t": s["trouser"]},
        )
        s["business_id"] = str(
            conn.execute(text("SELECT id FROM businesses WHERE name = 'Noor Test'")).scalar()
        )
        conn.execute(
            text(
                "INSERT INTO shop_settings (business_id, max_discount_pct, delivery_fee, free_delivery_over, "
                "delivery_days_city, delivery_days_other) VALUES (:b, 10, 250, 1000, 2, 4)"
            ),
            {"b": s["business_id"]},
        )
    return s


@pytest.fixture
def wa(shop, admin_engine):
    """The test shop owns WhatsApp number PNID; a fake messenger records replies (tests/test_whatsapp.py)."""
    from app import whatsapp
    from tests.test_whatsapp import PNID, FakeMessenger, FakeTranscriber

    with admin_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO whatsapp_numbers (phone_number_id, business_id) VALUES (:p, :b)"),
            {"p": PNID, "b": shop["business_id"]},
        )
    fake = FakeMessenger()
    whatsapp.set_clients(fake, FakeTranscriber("maroon kurta hai?"))
    yield fake
    whatsapp.set_clients(None, None)
