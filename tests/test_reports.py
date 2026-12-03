"""Saved reports record who made them and how."""
from tests.conftest import login

PRODUCT = {"sku": "COF-001", "name": "House Blend", "price": 14.99, "cost": 7.5, "quantity": 2, "reorder_level": 4}


def _setup(client):
    owner, staff = login(client, "owner", "owner1234"), login(client, "staff", "staff1234")
    client.post("/products", json=PRODUCT, headers=owner)
    return owner, staff


def test_snapshot_report_by_owner(client):
    owner, _ = _setup(client)
    r = client.post("/saved-reports", json={"title": "Weekly"}, headers=owner)
    assert r.status_code == 201
    body = r.json()
    assert body["kind"] == "snapshot" and body["via"] == "manual"
    assert (body["created_by"], body["created_role"], body["note"]) == ("owner", "owner", None)
    assert "House Blend" in body["body"] and "Low stock (1)" in body["body"]


def test_written_report_by_employee(client):
    owner, staff = _setup(client)
    r = client.post("/saved-reports", json={"title": "Shift notes", "body": "Milk ran out at 3pm."}, headers=staff).json()
    assert (r["kind"], r["created_by"], r["created_role"]) == ("written", "staff", "employee")
    listed = client.get("/saved-reports", headers=owner).json()
    assert [x["title"] for x in listed] == ["Shift notes"] and "body" not in listed[0]
    assert client.get(f"/saved-reports/{r['id']}", headers=owner).json()["body"] == "Milk ran out at 3pm."


def test_assistant_creates_report_and_notes_it(client):
    _, staff = _setup(client)
    reply = client.post("/assistant", json={"message": "please create a report", "history": []}, headers=staff).json()["reply"]
    assert "Saved report" in reply
    r = client.get("/saved-reports", headers=staff).json()[0]
    assert (r["via"], r["created_by"], r["created_role"]) == ("assistant", "staff", "employee")
    assert "AI assistant" in r["note"] and "staff" in r["note"]


def test_plain_report_question_does_not_save(client):
    owner, _ = _setup(client)
    assert "Products:" in client.post("/assistant", json={"message": "give me a report", "history": []}, headers=owner).json()["reply"]
    assert client.get("/saved-reports", headers=owner).json() == []


def test_only_owner_deletes_and_login_required(client):
    owner, staff = _setup(client)
    rid = client.post("/saved-reports", json={}, headers=staff).json()["id"]
    assert client.delete(f"/saved-reports/{rid}", headers=staff).status_code == 403
    assert client.get("/saved-reports").status_code == 401
    assert client.delete(f"/saved-reports/{rid}", headers=owner).status_code == 204
    assert client.get(f"/saved-reports/{rid}", headers=owner).status_code == 404


def test_assistant_read_tools_work(client):
    from app import agent_tools
    owner, _ = _setup(client)
    assert "House Blend [COF-001]" in agent_tools.list_products()
    assert "No products found" in agent_tools.list_products("Nothing")
    assert "owner" in agent_tools.recent_changes()


def test_ai_written_report_gets_verified_data(client):
    from app import agent_tools
    _setup(client)
    token = agent_tools.acting_user.set("owner")
    try:
        msg = agent_tools.create_report("Dairy notes", "Milk looks fine.")
    finally:
        agent_tools.acting_user.reset(token)
    assert "Saved report" in msg
    owner = login(client, "owner", "owner1234")
    body = client.get("/saved-reports/1", headers=owner).json()["body"]
    assert body.startswith("Milk looks fine.") and "Verified data" in body and "House Blend" in body


def test_download_pdf_and_csv(client):
    owner, staff = _setup(client)
    rid = client.post("/saved-reports", json={"title": "Weekly — stock", "body": "Milk “low” again"}, headers=staff).json()["id"]
    pdf = client.get(f"/saved-reports/{rid}/download?format=pdf", headers=owner)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    csv_ = client.get(f"/saved-reports/{rid}/download?format=csv", headers=owner)
    assert csv_.headers["content-type"].startswith("text/csv")
    text = csv_.content.decode("utf-8-sig")
    assert "Made by,staff (employee)" in text and "Milk" in text
    assert client.get(f"/saved-reports/{rid}/download?format=exe", headers=owner).status_code == 422
    assert client.get(f"/saved-reports/{rid}/download").status_code == 401
