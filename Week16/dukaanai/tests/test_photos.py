"""Product photos (Day 3): search by a customer's photo, send product photos, demo photo data."""

import json
from pathlib import Path

from sqlalchemy import text

from app.photo_search import PhotoLook
from app.sales_tools import AgentContext, run_tool
from app.whatsapp_inbox import PHOTO_FAILED
from seed.photos import PHOTOS, apply_photos
from tests.conftest import add_product
from tests.test_agent import R, T, say
from tests.test_whatsapp import CUSTOMER, payload, post

MAROON = PhotoLook(
    is_product=True,
    item="kurta",
    colour="maroon",
    details="paisley print, long sleeves",
    search_words="maroon kurta paisley print",
    summary="A maroon kurta with a paisley print.",
)
LINK = "https://images.unsplash.com/photo-123?w=1080"


def photo_msg(caption: str = "", media: str = "img1", mid: str = "wamid.p1") -> dict:
    return {"from": CUSTOMER, "id": mid, "type": "image", "image": {"id": media, "caption": caption}}


def _give_photo(admin_engine, product_id: str, look: str = "") -> None:
    extra = {"look": look, "photo_by": {"name": "Imana"}}
    with admin_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE products SET image_path = :l, attributes = attributes || CAST(:a AS jsonb) "
                "WHERE id = :p"
            ),
            {"l": LINK, "a": json.dumps(extra), "p": product_id},
        )


def test_customer_photo_becomes_a_catalogue_search(client, shop, wa, fake_ai, admin_engine):
    ai = fake_ai(
        MAROON, T("search_products", query="maroon kurta paisley print"), R("Ji, milta julta kurta hai.")
    )
    post(client, payload(photo_msg("yeh wala hai?")))
    agent_reads = " ".join(map(str, ai.calls[1][1]))
    assert "Search the catalogue with: maroon kurta paisley print" in agent_reads
    assert "yeh wala hai?" in agent_reads
    assert wa.sent[-1][2] == "Ji, milta julta kurta hai."
    with admin_engine.connect() as conn:
        row = conn.execute(text("SELECT kind, meta FROM messages WHERE sender = 'customer'")).one()
    assert row.kind == "image" and row.meta["photo"]["colour"] == "maroon"


def test_photo_that_is_not_a_product_is_said_so(client, shop, wa, fake_ai):
    selfie = PhotoLook(is_product=False, summary="A person smiling.")
    ai = fake_ai(selfie, R("Ji, kis cheez ki talash hai?"))
    post(client, payload(photo_msg()))
    assert "does not show a product" in " ".join(map(str, ai.calls[1][1]))


def test_photo_the_ai_cannot_read_gets_a_fixed_reply(client, shop, wa, fake_ai):
    ai = fake_ai(RuntimeError("bad image"))
    post(client, payload(photo_msg(mid="wamid.p2")))
    assert wa.sent[-1][2] == PHOTO_FAILED and len(ai.calls) == 1  # the agent was not asked


def test_agent_sends_the_product_photo_after_its_reply(client, shop, wa, fake_ai, admin_engine):
    _give_photo(admin_engine, shop["kurta"])
    fake_ai(T("send_photo", product_id=shop["kurta"]), R("Ji, photo bhej rahe hain."))
    post(
        client, payload({"from": CUSTOMER, "id": "wamid.t", "type": "text", "text": {"body": "photo dikhao"}})
    )
    assert wa.sent[-1][2] == "Ji, photo bhej rahe hain."
    assert wa.images == [(LINK, "A-line Kurta – Maroon - Rs 150\nPhoto: Imana / Unsplash")]


def test_product_without_photo_cannot_be_sent(shop, fake_ai):
    fake_ai(T("send_photo", product_id=shop["trouser"]), R("Ji, iski photo abhi nahi hai."))
    result = say(shop, "trouser ki photo?")
    assert "no photo" in result.tool_calls[0]["result"]["error"] and result.photos == []


def test_search_also_matches_what_the_photo_shows(shop, admin_engine):
    _give_photo(admin_engine, shop["shawl"], look="A soft grey wool shawl with tassels.")
    from app.db import SessionLocal

    with SessionLocal() as session:
        session.info["business_id"] = shop["business_id"]
        found = run_tool(AgentContext(session, shop["business_id"]), "search_products", {"query": "tassels"})
    assert [p["name"] for p in found["products"]] == ["Woollen Shawl – Grey"]
    assert found["products"][0]["has_photo"] is True


def test_seed_attaches_photos_by_sku_and_keeps_other_attributes(client, shop, app_engine, admin_engine):
    pid = add_product(client, shop, "NB-KRT-08", "A-line Kurta – Maroon (demo)")["id"]
    with admin_engine.begin() as conn:
        conn.execute(
            text('UPDATE products SET attributes = \'{"colour": "maroon"}\' WHERE id = :p'), {"p": pid}
        )
    assert apply_photos(app_engine, [shop["business_id"]]) == 1
    with admin_engine.connect() as conn:
        row = conn.execute(
            text("SELECT image_path, attributes FROM products WHERE id = :p"), {"p": pid}
        ).one()
    assert row.image_path.startswith("https://images.unsplash.com/")
    assert row.attributes["colour"] == "maroon" and "paisley" in row.attributes["look"]
    assert row.attributes["photo_by"]["name"] == "IMANA"


def test_demo_photos_are_credited_and_hotlinked():
    photos = json.loads(PHOTOS.read_text(encoding="utf-8"))
    credits = (Path(PHOTOS).parent / "CREDITS.md").read_text(encoding="utf-8")
    assert len(photos) == 20
    for sku, p in photos.items():
        assert p["regular"].startswith("https://images.unsplash.com/"), sku
        assert "utm_source=dukaanai_demo" in p["page"] and "utm_source" in p["photographer_page"]
        assert p["look"]["summary"] and sku in credits and p["photographer"] in credits


def test_reply_cannot_promise_a_photo_that_was_not_sent(shop, fake_ai):
    fake_ai(R("Ji, photo bhej rahe hain."), R("Ji, photo bhejein?"))
    result = say(shop, "kurta kaisa dikhta hai?")
    assert result.checks[0]["code"] == "photo_not_sent" and result.reply == "Ji, photo bhejein?"


def test_photo_claim_pattern():
    from app.agent import PHOTO_CLAIM

    for claim in ["Ji, photo bhej rahe hain.", "Tasveer bhej di hai", "I have sent the picture"]:
        assert PHOTO_CLAIM.search(claim), claim
    for fine in ["Photo bhejein?", "Is ki photo nahi hai.", "Kya aap photo dekhna chahein ge?"]:
        assert not PHOTO_CLAIM.search(fine), fine
