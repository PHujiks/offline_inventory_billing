import os

import pytest
from cryptography import x509
from fastapi.testclient import TestClient

from shopapp.certs import ensure_server_cert
from shopapp.main import create_app
from test_api import client, make_purchase, make_supplier  # noqa: F401  (fixture)


def _sale(c, code, meters, **kw):
    b = c.get(f"/api/bundles/by-code/{code}").json()
    r = c.post("/api/sales", json={"items": [{"bundle_id": b["id"], "meters": meters}], **kw})
    assert r.status_code == 200, r.text
    return c.get(f"/api/sales/{r.json()['id']}").json()


def test_return_creates_credit_note_and_restores_stock(client):
    make_purchase(client, make_supplier(client))
    cust = client.post("/api/parties", json={"kind": "customer", "name": "Verma"}).json()["id"]
    sale = _sale(client, "S-0001", 10, customer_id=cust, paid=0, payment_mode="udhaar")
    assert client.get(f"/api/parties/{cust}").json()["balance"] == 1050
    item = sale["items"][0]
    r = client.post(f"/api/sales/{sale['id']}/return", json={"items": [{"sale_item_id": item["id"], "meters": 4}], "reason": "colour mismatch"})
    assert r.status_code == 200, r.text
    note = r.json()
    assert note["note_no"].startswith("CN") and note["total"] == 420
    assert note["refunded"] == 0  # customer owed money, so it is adjusted in udhaar
    assert client.get(f"/api/parties/{cust}").json()["balance"] == 630
    assert client.get("/api/bundles/by-code/S-0001").json()["remaining_m"] == 34
    # can't return more than was sold
    r = client.post(f"/api/sales/{sale['id']}/return", json={"items": [{"sale_item_id": item["id"], "meters": 7}]})
    assert r.status_code == 400
    d = sale["sale_date"]
    g = client.get(f"/api/reports/gst?frm={d}&to={d}").json()
    assert g["credit_notes"]["count"] == 1 and g["net"]["taxable"] == 600
    assert "CREDIT NOTE" in client.get(f"/credit-note/{note['id']}").text


def test_walkin_return_refunds_cash(client):
    make_purchase(client, make_supplier(client))
    sale = _sale(client, "S-0001", 2)
    r = client.post(f"/api/sales/{sale['id']}/return", json={"items": [{"sale_item_id": sale["items"][0]["id"], "meters": 2}]}).json()
    assert r["refunded"] == 210
    daily = client.get(f"/api/reports/daily?d={sale['sale_date']}").json()
    assert daily["refunds"] == 210 and daily["cash_net"] == 0 - 500  # 210 in, 210 out, 500 paid to supplier


def test_edit_bill_replaces_it(client):
    make_purchase(client, make_supplier(client))
    sale = _sale(client, "S-0001", 40)  # the whole bundle
    b = client.get("/api/bundles/by-code/S-0001").json()
    assert b["remaining_m"] == 0
    # preview of an edit counts the old bill's cloth as available
    pv = client.post("/api/sales/preview", json={"items": [{"bundle_id": b["id"], "meters": 38}], "replaces_sale_id": sale["id"]})
    assert pv.status_code == 200, pv.text
    assert client.get("/api/bundles/by-code/S-0001").json()["remaining_m"] == 0  # preview changed nothing
    r = client.post("/api/sales", json={"items": [{"bundle_id": b["id"], "meters": 38}], "replaces_sale_id": sale["id"]})
    assert r.status_code == 200, r.text
    old = client.get(f"/api/sales/{sale['id']}").json()
    assert old["cancelled"] == 1 and old["replaced_by"] == r.json()["id"]
    assert client.get("/api/bundles/by-code/S-0001").json()["remaining_m"] == 2
    log = client.get("/api/audit").json()
    assert log[0]["action"] == "edit" and log[0]["entity"] == "sale"


def test_staff_cannot_cancel_others_bill(client):
    make_purchase(client, make_supplier(client))
    sale = _sale(client, "S-0001", 1)
    client.post("/api/users", json={"name": "Ravi", "pin": "5678"})
    staff = TestClient(client.app)
    staff.post("/api/login", json={"name": "Ravi", "pin": "5678"})
    assert staff.post(f"/api/sales/{sale['id']}/cancel", json={"reason": "x"}).status_code == 403
    assert staff.get("/api/audit").status_code == 403


def test_stock_adjust_needs_reason_and_is_logged(client):
    make_purchase(client, make_supplier(client))
    b = client.get("/api/bundles/by-code/S-0001").json()
    assert client.post(f"/api/bundles/{b['id']}/adjust", json={"remaining_m": 38, "reason": ""}).status_code == 400
    assert client.post(f"/api/bundles/{b['id']}/adjust", json={"remaining_m": 38, "reason": "2 m damaged"}).status_code == 200
    h = client.get(f"/api/bundles/{b['id']}").json()["history"]
    assert h[0]["type"] == "adjust" and h[0]["meters"] == -2


def test_supplier_return_and_purchase_cancel(client):
    sup = make_supplier(client)
    p = make_purchase(client, sup)
    bal = client.get(f"/api/parties/{sup}").json()["balance"]
    k = client.get("/api/bundles/by-code/K-0001").json()
    r = client.post("/api/supplier-returns", json={"bundle_id": k["id"], "meters": 10}).json()
    assert r["total"] == 105
    assert client.get(f"/api/parties/{sup}").json()["balance"] == bal - 105
    # purchase with moved cloth can't be cancelled
    assert client.post(f"/api/purchases/{p['id']}/cancel", json={"reason": "x"}).status_code == 400
    p2 = client.post("/api/purchases", json={"supplier_id": sup, "bundles": [{"purpose": "pant", "length_m": 20, "cost_per_m": 50}]}).json()
    assert client.post(f"/api/purchases/{p2['id']}/cancel", json={"reason": "entered twice"}).status_code == 200
    assert client.get(f"/api/parties/{sup}").json()["balance"] == bal - 105
    assert client.get(f"/api/bundles/{p2['bundles'][0]['id']}").json()["remaining_m"] == 0


def test_expenses_in_cash_book(client):
    client.post("/api/expenses", json={"amount": 150, "category": "tea & food"})
    client.post("/api/expenses", json={"amount": 2000, "category": "salary", "mode": "upi"})
    d = client.get("/api/reports/daily").json()
    assert d["expenses"] == 2150 and d["cash_out"] == 150


IMPORT_BUNDLES = """Code,Use,Cloth,Color,Pattern,Quality,Width,Meters,Sell rate,Cost rate,HSN,GST,Supplier,Notes
s-0500,shirt,Cotton,White,Plain,regular,58,40,110,70,5208,5,Old Supplier,
,Kurti,Rayon,Pink,Print,premium,44,"25.5",160,100,,,Old Supplier,
"""


def test_import_bundles_preview_then_save(client):
    r = client.post("/api/import/bundles", json={"csv": IMPORT_BUNDLES}).json()
    assert r["errors"] == [] and r["count"] == 2 and r["saved"] is False
    assert client.get("/api/bundles").json() == []
    r = client.post("/api/import/bundles", json={"csv": IMPORT_BUNDLES, "commit": True}).json()
    assert r["saved"] is True
    codes = sorted(b["code"] for b in client.get("/api/bundles").json())
    assert codes == ["K-0001", "S-0500"]
    assert client.get("/api/bundles/by-code/K-0001").json()["grade"] == "premium"
    sups = client.get("/api/parties?kind=supplier").json()
    assert [s["name"] for s in sups] == ["Old Supplier"]
    # importing again reports the duplicate code and saves nothing
    r = client.post("/api/import/bundles", json={"csv": IMPORT_BUNDLES, "commit": True}).json()
    assert r["saved"] is False and any("already in the app" in e for e in r["errors"])


def test_import_customers_with_udhaar(client):
    csv = "name,phone,udhaar\nSharma Tailors,9876543210,\"4,500\"\n,123,10\n"
    r = client.post("/api/import/customers", json={"csv": csv, "commit": True}).json()
    assert r["saved"] is False and r["errors"] == ["Row 3: name is empty"]
    r = client.post("/api/import/customers", json={"csv": csv.replace(",123,10\n", ""), "commit": True}).json()
    assert r["saved"] is True
    assert client.get("/api/parties?kind=customer").json()[0]["balance"] == 4500


def test_restore_from_backup(client):
    make_purchase(client, make_supplier(client))
    path = client.post("/api/backup").json()["paths"][0]
    _sale(client, "S-0001", 5)
    assert client.get("/api/bundles/by-code/S-0001").json()["remaining_m"] == 35
    with open(path, "rb") as f:
        r = client.post("/api/restore", content=f.read(), headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 200, r.text
    assert client.get("/api/bundles/by-code/S-0001").json()["remaining_m"] == 40
    assert client.post("/api/restore", content=b"not a db").status_code == 400


def test_labels_have_qr_and_thermal_invoice(client):
    make_purchase(client, make_supplier(client))
    html = client.get("/labels?unprinted=1").text
    assert html.count("class='lab'") == 2
    ids = [b["id"] for b in client.get("/api/bundles").json()]
    client.post("/api/bundles/mark-printed", json={"ids": ids})
    assert client.get("/labels?unprinted=1").text.count("class='lab'") == 0
    sale = _sale(client, "S-0001", 1)
    assert "80mm" in client.get(f"/invoice/{sale['id']}?size=80").text


def test_server_cert_covers_ips_and_is_reused(tmp_path):
    crt, key = ensure_server_cert(str(tmp_path), ["192.168.1.20"])
    cert = x509.load_pem_x509_certificate(open(crt, "rb").read())
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "192.168.1.20" in [str(i) for i in san.get_values_for_type(x509.IPAddress)]
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days <= 825
    m1 = os.path.getmtime(crt)
    ensure_server_cert(str(tmp_path), ["192.168.1.20"])
    assert os.path.getmtime(crt) == m1
    ca_m = os.path.getmtime(tmp_path / "shop-ca.crt")
    ensure_server_cert(str(tmp_path), ["192.168.1.55"])  # PC got a new address
    assert os.path.getmtime(tmp_path / "shop-ca.crt") == ca_m  # phones keep trusting the same CA


def test_ca_download(tmp_path):
    from shopapp.certs import ensure_ca
    ensure_ca(str(tmp_path / "certs"))
    app = create_app(str(tmp_path / "s.db"), cert_dir=str(tmp_path / "certs"))
    r = TestClient(app).get("/shop-ca.crt")
    assert r.status_code == 200 and b"BEGIN CERTIFICATE" in r.content
