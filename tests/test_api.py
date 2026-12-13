import pytest
from fastapi.testclient import TestClient

from shopapp.barcode import code128_modules
from shopapp.gst import amount_in_words, compute_bill, norm_code
from shopapp.main import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "shop.db"), str(tmp_path / "backups"))
    c = TestClient(app)
    r = c.post("/api/setup", json={"owner_name": "Owner", "pin": "1234", "shop_name": "Test Shop"})
    assert r.status_code == 200
    c.put("/api/settings", json={"shop_state_code": "09", "shop_gstin": "09ABCDE1234F1Z5"})
    return c


def make_supplier(c, name="Surat Mills"):
    return c.post("/api/parties", json={"kind": "supplier", "name": name, "state_code": "24"}).json()["id"]


def make_purchase(c, sup):
    return c.post("/api/purchases", json={
        "supplier_id": sup, "bill_no": "S-1", "tax": 50, "paid": 500,
        "bundles": [
            {"purpose": "shirt", "fabric": "Cotton", "color": "Blue", "pattern": "Check", "length_m": 40, "cost_per_m": 20, "price_per_m": 100},
            {"purpose": "kurta", "fabric": "Rayon", "color": "Red", "pattern": "Print", "grade": "premium", "length_m": 30, "cost_per_m": 10, "price_per_m": 200},
        ],
    }).json()


def test_norm_code():
    assert norm_code("k-0012") == norm_code("K 0012") == "K0012"


def test_amount_words():
    assert amount_in_words(125430) == "Rupees One Lakh Twenty Five Thousand Four Hundred Thirty Only"
    assert amount_in_words(1) == "Rupees One Only"


def test_compute_bill_intrastate_and_inclusive():
    b = compute_bill([{"meters": 2, "rate": 100, "gst_rate": 5}], interstate=False, prices_include_gst=False)
    assert (b["taxable"], b["cgst"], b["sgst"], b["igst"], b["total"]) == (200, 5, 5, 0, 210)
    b = compute_bill([{"meters": 1, "rate": 105, "gst_rate": 5}], interstate=True, prices_include_gst=True)
    assert b["taxable"] == 100 and b["igst"] == 5 and b["total"] == 105


def test_code128_checksum():
    # PJJ123C with start B: checksum value 55 -> pattern 311321, then stop
    mods = code128_modules("PJJ123C")
    assert sum(mods) == 11 * (1 + 7 + 1) + 13
    assert "".join(map(str, mods[-13:-7])) == "311321"


def test_login_flow(client, tmp_path):
    assert client.get("/api/me").json()["role"] == "owner"
    client.post("/api/users", json={"name": "Ravi", "pin": "5678"})
    c2 = TestClient(client.app)
    assert c2.get("/api/me").status_code == 401
    assert c2.post("/api/login", json={"name": "Ravi", "pin": "0000"}).status_code == 401
    assert c2.post("/api/login", json={"name": "Ravi", "pin": "5678"}).status_code == 200
    assert c2.get("/api/me").json()["role"] == "staff"
    assert c2.put("/api/settings", json={"shop_name": "x"}).status_code == 403


def test_purchase_creates_bundles_with_codes(client):
    sup = make_supplier(client)
    p = make_purchase(client, sup)
    codes = [b["code"] for b in p["bundles"]]
    assert codes == ["S-0001", "K-0001"]
    assert p["total"] == 40 * 20 + 30 * 10 + 50
    led = client.get(f"/api/parties/{sup}").json()
    assert led["balance"] == p["total"] - 500
    # handwritten code typed in a different style still finds the bundle
    b = client.get("/api/bundles/by-code/s 0001").json()
    assert b["remaining_m"] == 40
    # duplicate manual code refused
    r = client.post("/api/bundles", json={"code": "s-0001", "length_m": 5})
    assert r.status_code == 400


def test_search_by_purpose_and_grade(client):
    make_purchase(client, make_supplier(client))
    assert [b["code"] for b in client.get("/api/bundles?purpose=kurta").json()] == ["K-0001"]
    assert [b["code"] for b in client.get("/api/bundles?grade=premium").json()] == ["K-0001"]
    assert [b["code"] for b in client.get("/api/bundles?q=blue check").json()] == ["S-0001"]


def test_sale_reduces_stock_and_udhaar(client):
    make_purchase(client, make_supplier(client))
    s1 = client.get("/api/bundles/by-code/S-0001").json()
    k1 = client.get("/api/bundles/by-code/K-0001").json()
    cust = client.post("/api/parties", json={"kind": "customer", "name": "Sharma Tailors", "phone": "9876543210", "opening_balance": 100}).json()["id"]

    pv = client.post("/api/sales/preview", json={"items": [{"bundle_id": s1["id"], "meters": 2.5}]}).json()
    assert pv["total"] == round(250 * 1.05)

    r = client.post("/api/sales", json={
        "customer_id": cust, "items": [{"bundle_id": s1["id"], "meters": 2.5}, {"bundle_id": k1["id"], "whole": True}],
        "payment_mode": "udhaar", "paid": 1000,
    })
    assert r.status_code == 200, r.text
    sale = client.get(f"/api/sales/{r.json()['id']}").json()
    assert sale["taxable"] == 250 + 30 * 200
    assert sale["cgst"] == sale["sgst"] == round(6250 * 0.025, 2)
    assert sale["invoice_no"].startswith("INV")
    assert client.get(f"/api/bundles/{s1['id']}").json()["remaining_m"] == 37.5
    assert client.get(f"/api/bundles/{k1['id']}").json()["remaining_m"] == 0
    assert client.get(f"/api/parties/{cust}").json()["balance"] == 100 + sale["total"] - 1000

    # can't oversell
    r = client.post("/api/sales", json={"items": [{"bundle_id": s1["id"], "meters": 50}]})
    assert r.status_code == 400
    # walk-in on credit is refused
    r = client.post("/api/sales", json={"items": [{"bundle_id": s1["id"], "meters": 1}], "paid": 0})
    assert r.status_code == 400

    # payment received
    client.post("/api/payments", json={"party_id": cust, "amount": 100})
    bal = client.get(f"/api/parties/{cust}").json()["balance"]
    assert bal == sale["total"] - 1000

    # cancel puts stock and balance back
    assert client.post(f"/api/sales/{sale['id']}/cancel", json={}).status_code == 400  # reason needed
    assert client.post(f"/api/sales/{sale['id']}/cancel", json={"reason": "wrong customer"}).status_code == 200
    assert client.get(f"/api/bundles/{k1['id']}").json()["remaining_m"] == 30
    assert client.get(f"/api/parties/{cust}").json()["balance"] == 0


def test_interstate_gst_and_reports(client):
    make_purchase(client, make_supplier(client))
    s1 = client.get("/api/bundles/by-code/S-0001").json()
    r = client.post("/api/sales", json={"customer_name": "Delhi Traders", "customer_gstin": "07AAAAA0000A1Z5",
                                         "items": [{"bundle_id": s1["id"], "meters": 10}]})
    sale = client.get(f"/api/sales/{r.json()['id']}").json()
    assert sale["igst"] == 50 and sale["cgst"] == 0 and sale["interstate"] == 1
    d = sale["sale_date"]
    g = client.get(f"/api/reports/gst?frm={d}&to={d}").json()
    assert g["b2b"]["count"] == 1 and g["b2b"]["igst"] == 50
    assert g["hsn"][0]["meters"] == 10
    csv = client.get(f"/api/reports/gst.csv?frm={d}&to={d}").text
    assert "Delhi Traders" in csv
    daily = client.get(f"/api/reports/daily?d={d}").json()
    assert daily["bills"] == 1 and daily["meters_sold"] == 10
    inv = client.get(f"/invoice/{sale['id']}").text
    assert "TAX INVOICE" in inv and "IGST" in inv and "Rupees One Thousand Fifty Only" in inv
    labels = client.get(f"/labels?ids={s1['id']}").text
    assert "S-0001" in labels and "<svg" in labels


def test_invoice_numbers_sequential(client):
    make_purchase(client, make_supplier(client))
    s1 = client.get("/api/bundles/by-code/S-0001").json()
    nos = [client.post("/api/sales", json={"items": [{"bundle_id": s1["id"], "meters": 1}]}).json()["invoice_no"] for _ in range(3)]
    assert [n[-4:] for n in nos] == ["0001", "0002", "0003"]


def test_backup(client, tmp_path):
    r = client.post("/api/backup")
    assert r.status_code == 200
    assert r.json()["paths"][0].endswith(".db")
