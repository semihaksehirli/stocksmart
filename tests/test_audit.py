"""Every stock change records who made it."""
from app import services
from app.models import PosConnection
from app.pos import sync as pos_sync
from app.pos.base import SaleLine
from tests.conftest import login

PRODUCT = {"sku": "COF-001", "name": "House Blend", "price": 14.99, "cost": 7.5, "quantity": 10, "reorder_level": 4}


def _moves(client, headers):
    return client.get("/movements", headers=headers).json()


def test_movements_show_who_made_them(client):
    owner, staff = login(client, "owner", "owner1234"), login(client, "staff", "staff1234")
    pid = client.post("/products", json=PRODUCT, headers=owner).json()["id"]
    client.post("/movements", json={"product_id": pid, "type": "sale", "quantity": 2}, headers=staff)
    client.post("/movements", json={"product_id": pid, "type": "adjustment", "quantity": -1}, headers=owner)
    # newest first: the owner's adjustment, the employee's sale, then the opening stock the owner entered
    assert [(m["type"], m["recorded_by"]) for m in _moves(client, owner)] == [
        ("adjustment", "owner"), ("sale", "staff"), ("adjustment", "owner")]


def test_assistant_credits_the_person_who_asked(client):
    owner, staff = login(client, "owner", "owner1234"), login(client, "staff", "staff1234")
    client.post("/products", json=PRODUCT, headers=owner)
    r = client.post("/assistant", json={"message": "sold 3 COF-001", "history": []}, headers=staff)
    assert "Recorded sale" in r.json()["reply"]
    latest = _moves(client, owner)[0]
    assert (latest["type"], latest["recorded_by"], latest["note"]) == ("sale", "staff", "Recorded by assistant")


def test_name_survives_the_account_being_deleted(client):
    owner = login(client, "owner", "owner1234")
    pid = client.post("/products", json=PRODUCT, headers=owner).json()["id"]
    sam_id = client.post("/team", json={"username": "sam", "password": "samspass123"}, headers=owner).json()["id"]
    sam = login(client, "sam", "samspass123")
    client.post("/movements", json={"product_id": pid, "type": "sale", "quantity": 1}, headers=sam)
    assert client.delete(f"/team/{sam_id}", headers=owner).status_code == 204
    assert _moves(client, owner)[0]["recorded_by"] == "sam"


def test_pos_sales_are_marked_as_pos(db):
    p = services.create_product(db, sku="A-1", name="Item", price=5, cost=2, quantity=10)
    conn = PosConnection(provider="generic", name="Front counter")
    db.add(conn)
    db.commit()
    assert pos_sync.apply_lines(db, conn, [SaleLine(external_id="l1", quantity=2, order_id="o1", sku="A-1")])["applied"] == 1
    assert services.list_movements(db, p.id)[0].recorded_by == "POS: Front counter"


def test_old_entries_have_no_name_and_old_database_is_upgraded(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from app.db import init_db

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE stock_movements (id INTEGER PRIMARY KEY, product_id INTEGER, type VARCHAR(20), change INTEGER, quantity_after INTEGER, note VARCHAR(200), created_at DATETIME)"))
        c.execute(text("INSERT INTO stock_movements (product_id, type, change, quantity_after) VALUES (1, 'sale', -1, 4)"))
    init_db(engine)
    init_db(engine)
    assert "recorded_by" in {col["name"] for col in inspect(engine).get_columns("stock_movements")}
    with engine.connect() as c:
        assert c.execute(text("SELECT recorded_by FROM stock_movements")).scalar() is None
