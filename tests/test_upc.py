import pytest

from app import agent_tools, services
from tests.conftest import login

UPC = "012345678905"   # UPC-A
PRODUCT = {"sku": "COF-001", "name": "House Blend", "price": 14.99, "cost": 7.5, "quantity": 10, "reorder_level": 4, "upc": UPC}


def _owner_with_product(client):
    owner = login(client, "owner", "owner1234")
    r = client.post("/products", json=PRODUCT, headers=owner)
    assert r.status_code == 201, r.text
    return owner, r.json()


def test_product_keeps_its_barcode(client):
    owner, p = _owner_with_product(client)
    assert p["upc"] == UPC
    assert client.get(f"/products/{p['id']}", headers=owner).json()["upc"] == UPC


def test_lookup_by_scanned_code(client):
    owner, p = _owner_with_product(client)
    staff = login(client, "staff", "staff1234")   # employees can scan too
    for code in (UPC, "0" + UPC, "0 1234 5678 905", "COF-001", "cof-001"):
        r = client.get("/products/lookup", params={"code": code}, headers=staff)
        assert r.status_code == 200 and r.json()["id"] == p["id"], code
    assert client.get("/products/lookup", params={"code": "999999999999"}, headers=staff).status_code == 404
    assert client.get("/products/lookup", params={"code": UPC}).status_code == 401


def test_barcode_validation_and_duplicates(client):
    owner, p = _owner_with_product(client)
    other = {**PRODUCT, "sku": "COF-002", "name": "Espresso"}
    assert client.post("/products", json=other, headers=owner).status_code == 400            # already used
    assert client.post("/products", json={**other, "upc": "0" + UPC}, headers=owner).status_code == 400   # same code, EAN form
    assert client.post("/products", json={**other, "upc": "12ab"}, headers=owner).status_code == 400
    assert client.post("/products", json={**other, "upc": "1234567"}, headers=owner).status_code == 400   # too short
    assert client.post("/products", json={**other, "upc": None}, headers=owner).status_code == 201       # barcode is optional
    assert client.post("/products", json={**other, "sku": "COF-003", "upc": ""}, headers=owner).status_code == 201


def test_set_change_and_clear_barcode(client):
    owner, p = _owner_with_product(client)
    url = f"/products/{p['id']}"
    assert client.patch(url, json={"upc": "4006381333931"}, headers=owner).json()["upc"] == "4006381333931"
    assert client.patch(url, json={"name": "Renamed"}, headers=owner).json()["upc"] == "4006381333931"   # untouched
    assert client.patch(url, json={"upc": None}, headers=owner).json()["upc"] is None                    # cleared
    assert client.get("/products/lookup", params={"code": "4006381333931"}, headers=owner).status_code == 404
    staff = login(client, "staff", "staff1234")
    assert client.patch(url, json={"upc": UPC}, headers=staff).status_code == 403


def test_search_and_services_find_by_barcode(db):
    p = services.create_product(db, sku="A-1", name="Item", price=5, cost=2, quantity=3, upc=UPC)
    assert services.find_product(db, UPC) is p
    assert services.find_product(db, "0" + UPC) is p
    assert services.search_products(db, "45678") == [p]
    with pytest.raises(services.InventoryError):
        services.create_product(db, sku="A-2", name="Dup", price=1, cost=1, upc=UPC)


def test_assistant_understands_a_scanned_code(db):
    services.create_product(db, sku="A-1", name="Item", price=5, cost=2, quantity=3, upc=UPC)
    assert "3 on hand" in agent_tools.answer_offline(UPC)
    assert "Recorded sale of 2" in agent_tools.answer_offline(f"sold 2 {UPC}")


def test_old_products_table_is_upgraded(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from app.db import init_db

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE products (id INTEGER PRIMARY KEY, sku VARCHAR(40), name VARCHAR(120))"))
        c.execute(text("INSERT INTO products (sku, name) VALUES ('A-1', 'Item'), ('A-2', 'Other')"))
    init_db(engine)
    init_db(engine)
    assert "upc" in {col["name"] for col in inspect(engine).get_columns("products")}
    with engine.begin() as c:   # several products may have no barcode, but two can't share one
        c.execute(text("UPDATE products SET upc = '012345678905' WHERE sku = 'A-1'"))
        with pytest.raises(Exception):
            c.execute(text("UPDATE products SET upc = '012345678905' WHERE sku = 'A-2'"))
