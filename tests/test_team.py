from app import agent_tools
from tests.conftest import login

NEW = {"username": "Sam", "password": "samspass123"}
PRODUCT = {"sku": "COF-001", "name": "House Blend", "price": 14.99, "cost": 7.5, "quantity": 10, "reorder_level": 4}


def _setup(client):
    owner = login(client, "owner", "owner1234")
    pid = client.post("/products", json=PRODUCT, headers=owner).json()["id"]
    return owner, pid


def _sale(client, headers, pid, kind="sale", qty=1):
    return client.post("/movements", json={"product_id": pid, "type": kind, "quantity": qty}, headers=headers)


def test_owner_adds_employee_who_can_log_in(client):
    owner = login(client, "owner", "owner1234")
    r = client.post("/team", json=NEW, headers=owner)
    assert r.status_code == 201
    body = r.json()
    assert body["username"] == "sam" and body["role"] == "employee" and body["active"] is True
    assert body["access"] == {"sell": True, "receive": True, "adjust": False, "history": True}
    me = client.get("/auth/me", headers=login(client, "sam", "samspass123")).json()
    assert me["role"] == "employee" and me["access"]["sell"] is True


def test_add_employee_validation(client):
    owner = login(client, "owner", "owner1234")
    assert client.post("/team", json={**NEW, "password": "short"}, headers=owner).status_code == 422
    assert client.post("/team", json={**NEW, "username": "a b!"}, headers=owner).status_code == 422
    assert client.post("/team", json={**NEW, "access": {"fly": True}}, headers=owner).status_code == 422
    assert client.post("/team", json=NEW, headers=owner).status_code == 201
    assert client.post("/team", json={**NEW, "username": "SAM"}, headers=owner).status_code == 400  # taken
    assert client.post("/team", json={**NEW, "username": "owner"}, headers=owner).status_code == 400


def test_only_owners_manage_team(client):
    staff = login(client, "staff", "staff1234")
    assert client.get("/team", headers=staff).status_code == 403
    assert client.post("/team", json=NEW, headers=staff).status_code == 403
    assert client.get("/team").status_code == 401


def test_list_shows_owners_first(client):
    owner = login(client, "owner", "owner1234")
    client.post("/team", json=NEW, headers=owner)
    people = client.get("/team", headers=owner).json()
    assert [p["role"] for p in people][0] == "owner"
    assert {p["username"] for p in people} == {"owner", "staff", "sam"}


def test_access_is_enforced(client):
    owner, pid = _setup(client)
    sam_id = client.post("/team", json={**NEW, "access": {"sell": True, "receive": False, "history": False}}, headers=owner).json()["id"]
    sam = login(client, "sam", "samspass123")
    assert _sale(client, sam, pid).status_code == 201
    assert _sale(client, sam, pid, "delivery", 5).status_code == 403
    assert _sale(client, sam, pid, "adjustment", -1).status_code == 403
    assert client.get("/movements", headers=sam).status_code == 403
    # the owner opens things up and it takes effect straight away (same login)
    r = client.patch(f"/team/{sam_id}", json={"access": {"receive": True, "adjust": True, "history": True}}, headers=owner)
    assert r.json()["access"] == {"sell": True, "receive": True, "adjust": True, "history": True}
    assert _sale(client, sam, pid, "delivery", 5).status_code == 201
    assert _sale(client, sam, pid, "adjustment", -1).status_code == 201
    assert client.get("/movements", headers=sam).status_code == 200
    # owners are never restricted
    assert _sale(client, owner, pid, "adjustment", 1).status_code == 201


def test_turning_an_account_off_and_on(client):
    owner = login(client, "owner", "owner1234")
    sam_id = client.post("/team", json=NEW, headers=owner).json()["id"]
    sam = login(client, "sam", "samspass123")
    assert client.patch(f"/team/{sam_id}", json={"active": False}, headers=owner).json()["active"] is False
    assert client.get("/auth/me", headers=sam).status_code == 401           # already-open session ends
    r = client.post("/auth/login", json={"username": "sam", "password": "samspass123"})
    assert r.status_code == 403 and "turned off" in r.json()["detail"]
    client.patch(f"/team/{sam_id}", json={"active": True}, headers=owner)
    assert client.get("/auth/me", headers=sam).status_code == 200
    assert client.post("/auth/login", json={"username": "sam", "password": "samspass123"}).status_code == 200


def test_reset_password_and_delete(client):
    owner = login(client, "owner", "owner1234")
    sam_id = client.post("/team", json=NEW, headers=owner).json()["id"]
    assert client.post(f"/team/{sam_id}/password", json={"new_password": "short"}, headers=owner).status_code == 422
    assert client.post(f"/team/{sam_id}/password", json={"new_password": "freshpass99"}, headers=owner).status_code == 204
    assert client.post("/auth/login", json={"username": "sam", "password": "samspass123"}).status_code == 401
    assert client.post("/auth/login", json={"username": "sam", "password": "freshpass99"}).status_code == 200
    assert client.delete(f"/team/{sam_id}", headers=owner).status_code == 204
    assert client.post("/auth/login", json={"username": "sam", "password": "freshpass99"}).status_code == 401
    assert client.delete(f"/team/{sam_id}", headers=owner).status_code == 404


def test_owner_accounts_are_protected(client):
    owner = login(client, "owner", "owner1234")
    owner_id = next(p["id"] for p in client.get("/team", headers=owner).json() if p["role"] == "owner")
    assert client.patch(f"/team/{owner_id}", json={"active": False}, headers=owner).status_code == 400
    assert client.delete(f"/team/{owner_id}", headers=owner).status_code == 400
    assert client.post(f"/team/{owner_id}/password", json={"new_password": "hackedpass1"}, headers=owner).status_code == 400
    assert client.get("/auth/me", headers=owner).status_code == 200


def test_assistant_respects_access():
    refused = "permission"
    assert refused in agent_tools.answer_offline("sold 3 SNK-001", allow=set())
    assert refused in agent_tools.answer_offline("received 12 DAI-002", allow={"record_sale"})
    # only stock-changing requests are refused, and an unrestricted user (owner) is unaffected
    assert refused not in agent_tools.answer_offline("hello", allow=set())
    assert agent_tools._denied("record_sale", None) is None
    assert agent_tools._denied("record_sale", {"record_sale"}) is None


def test_old_database_is_upgraded_in_place(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from app.db import init_db

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as c:   # a users table from before employee management existed
        c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(50), password_hash VARCHAR(200), role VARCHAR(20))"))
        c.execute(text("INSERT INTO users (username, password_hash, role) VALUES ('owner', 'x$y', 'owner')"))
    init_db(engine)
    init_db(engine)             # safe to run again
    assert {"active", "permissions"} <= {col["name"] for col in inspect(engine).get_columns("users")}
    with engine.connect() as c:
        assert c.execute(text("SELECT active FROM users")).scalar() == 1
