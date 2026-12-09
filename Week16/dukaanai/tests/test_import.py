"""Catalogue import: reading CSV / Excel, column mapping (rules vs AI), price-list photos, the checks,
saving, per-shop isolation and the page flow. The AI is a fake client (no key or network needed)."""

import io

from openpyxl import Workbook

from app.catalog_ai import (
    ColumnMapping,
    PriceList,
    check_drafts,
    map_columns,
    price_list_drafts,
    read_table,
    rows_to_drafts,
    rule_mapping,
)
from app.llm import LLMError
from tests.conftest import add_product, signup
from tests.test_bills import JPEG

MESSY_CSV = (
    b"Stock list - Dec 2026,,,\n"
    b"Item Description,Sale Rate,Purchase Rate,Maal\n"
    b'Lawn Suit 3pc,"Rs 4,500/-",3200,12\n'
    b"Chiffon Dupatta,1200,800,\n"
    b",,,\n"
    b"Silk Scarf,,500,3\n"
)


def _xlsx(rows) -> bytes:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------- reading files and mapping columns ----------


def test_read_table_skips_a_title_row_and_blank_lines_csv_and_excel():
    headers, rows = read_table(MESSY_CSV, "list.csv")
    assert headers == ["Item Description", "Sale Rate", "Purchase Rate", "Maal"]
    assert len(rows) == 3 and rows[0][0] == "Lawn Suit 3pc"
    xl = _xlsx([["My shop rates"], ["Naam", "Qeemat"], ["Nan", 40], ["Rusk", 250]])
    headers, rows = read_table(xl, "rates.xlsx")
    assert headers == ["Naam", "Qeemat"] and rows == [["Nan", "40"], ["Rusk", "250"]]


def test_rules_miss_unusual_names_but_the_ai_mapping_finds_them(fake_ai):
    headers, rows = read_table(MESSY_CSV, "list.csv")
    assert "name" not in rule_mapping(headers)  # "Item Description" is not a known synonym
    fake_ai(ColumnMapping(name="Item Description", price="Sale Rate", cost="Purchase Rate", stock="Maal"))
    mapping, method = map_columns(headers, rows)
    assert method == "ai" and mapping["price"] == "Sale Rate" and mapping["cost"] == "Purchase Rate"
    drafts = rows_to_drafts(headers, rows, mapping)
    assert [str(d["price"]) if d["price"] is not None else None for d in drafts] == ["4500", "1200", None]
    assert drafts[0]["stock"] == 12 and drafts[1]["stock"] == 0


def test_made_up_or_repeated_columns_from_the_ai_are_dropped_and_failure_falls_back_to_rules(fake_ai):
    headers = ["Name", "Price", "Cost"]
    fake_ai(ColumnMapping(name="Product", price="Price", cost="Price"))  # "Product" does not exist
    mapping, method = map_columns(headers, [["a", "1", "1"]])
    assert method == "rules" and mapping == {"name": "Name", "price": "Price", "cost": "Cost"}
    fake_ai(LLMError("quota"))
    assert map_columns(headers, [])[1] == "rules"


def test_price_list_prices_are_cleaned():
    pl = PriceList.model_validate({"items": [{"name": " Gol  Gappay ", "price": 150}, {"name": "Samosa"}]})
    drafts = price_list_drafts(pl)
    assert drafts[0]["name"] == "Gol Gappay" and drafts[0]["price"] == 150 and drafts[1]["price"] is None


# ---------- checks ----------


def test_checks_flag_missing_price_duplicates_and_products_the_shop_already_has():
    drafts = rows_to_drafts(
        ["n", "p", "c"],
        [
            ["Lawn Suit", "4500", "5000"],
            ["lawn suit", "4500", ""],
            ["Bread", "", ""],
            ["Chiffon Dupata", "900", ""],
        ],
        {"name": "n", "price": "p", "cost": "c"},
    )
    existing = [{"id": "x1", "name": "Chiffon Dupatta", "price": 800.0}]
    out = check_drafts(drafts, existing)
    assert "Cost is higher than the price" in out[0]["problems"] and out[0]["action"] == "add"
    assert out[1]["action"] == "skip" and "Same name as row 1" in out[1]["problems"][-1]
    assert out[2]["action"] == "skip" and "No price" in out[2]["problems"]
    assert out[3]["action"] == "update" and out[3]["match_id"] == "x1"  # spelling slip, new price


# ---------- API, isolation, pages ----------


def _products(client, shop):
    return {p["name"]: p for p in client.get("/api/products", headers=shop["headers"]).json()}


def test_preview_then_save_adds_updates_and_skips_only_in_this_shop(client, fake_ai):
    a = signup(client, "a@import.example", "Ayesha Boutique")
    b = signup(client, "b@import.example", "Bilal Mobiles", "mobile")
    add_product(client, a, "AB-1", "Chiffon Dupatta")
    add_product(client, b, "BM-1", "Lawn Suit 3pc")  # another shop's product must not count as a duplicate
    fake_ai(ColumnMapping(name="Item Description", price="Sale Rate", cost="Purchase Rate", stock="Maal"))
    r = client.post(
        "/api/import/preview", headers=a["headers"], files={"file": ("l.csv", MESSY_CSV, "text/csv")}
    )
    assert r.status_code == 200, r.text
    prev = r.json()
    assert prev["method"] == "ai" and prev["source"] == "sheet"
    assert [row["action"] for row in prev["rows"]] == ["add", "update", "skip"]
    assert _products(client, a)["Chiffon Dupatta"]["sale_price"] == "150.00"  # preview saves nothing

    r = client.post("/api/import/save", headers=a["headers"], json={"rows": prev["rows"][:2]})
    assert r.json() == {"added": 1, "updated": 1, "skipped": 0}
    mine = _products(client, a)
    assert mine["Lawn Suit 3pc"]["sale_price"] == "4500.00" and mine["Lawn Suit 3pc"]["stock_qty"] == 12
    assert mine["Chiffon Dupatta"]["sale_price"] == "1200.00"
    assert mine["Lawn Suit 3pc"]["sku"].startswith("AB-")
    assert _products(client, b)["Lawn Suit 3pc"]["sale_price"] == "150.00"

    # saving the same file again adds nothing: same names are never created twice
    again = client.post("/api/import/save", headers=a["headers"], json={"rows": prev["rows"][:1]})
    assert again.json()["added"] == 0

    # shop B cannot update shop A's product by sending its id
    row = {**prev["rows"][1], "action": "update", "price": 1}
    assert client.post("/api/import/save", headers=b["headers"], json={"rows": [row]}).json()["updated"] == 0
    assert _products(client, a)["Chiffon Dupatta"]["sale_price"] == "1200.00"


def test_photo_preview_and_bad_files(client, fake_ai):
    shop = signup(client, "p@import.example", "Photo Shop", "bakery_grocery")
    fake_ai(PriceList(items=[{"name": "Nan", "price": 40}], crossed_out=["Kulcha"]))
    r = client.post(
        "/api/import/preview", headers=shop["headers"], files={"file": ("r.jpg", JPEG, "image/jpeg")}
    )
    assert (
        r.status_code == 200 and r.json()["rows"][0]["price"] == 40 and r.json()["crossed_out"] == ["Kulcha"]
    )
    bad = client.post("/api/import/preview", headers=shop["headers"], files={"file": ("x.pdf", b"%PDF", "x")})
    assert bad.status_code == 415
    fake_ai(LLMError("daily limit"))
    r = client.post(
        "/api/import/preview", headers=shop["headers"], files={"file": ("r.jpg", JPEG, "image/jpeg")}
    )
    assert r.status_code == 502


def test_import_pages_review_edit_and_save(client, fake_ai):
    shop = signup(client, "page@import.example", "Page Shop")
    client.cookies.set("dukaan_token", shop["access_token"])
    assert "Import products" in client.get("/app/import").text
    fake_ai(ColumnMapping(name="Item Description", price="Sale Rate", cost="Purchase Rate", stock="Maal"))
    page = client.post("/app/import", files={"file": ("l.csv", MESSY_CSV, "text/csv")})
    assert "found by AI" in page.text and "Save products" in page.text
    form = {
        "rows": "3",
        "name_0": "Lawn Suit 3pc",
        "price_0": "4,600",  # the owner corrected the price
        "cost_0": "3200",
        "stock_0": "12",
        "action_0": "add",
        "name_1": "Chiffon Dupatta",
        "price_1": "",  # the owner forgot the price: the page asks again, nothing saved
        "action_1": "add",
        "name_2": "Silk Scarf",
        "action_2": "skip",
    }
    page = client.post("/app/import/save", data=form)
    assert "Row 2 (Chiffon Dupatta)" in page.text and _products(client, shop) == {}
    form["price_1"] = "1200"
    page = client.post("/app/import/save", data=form)
    assert "Saved: 2 new product(s)" in page.text
    assert _products(client, shop)["Lawn Suit 3pc"]["sale_price"] == "4600.00"
