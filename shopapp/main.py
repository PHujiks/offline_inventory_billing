"""HTTP API and pages. Runs on the shop PC; phones open it over the shop Wi-Fi."""
import csv
import html
import io
import json
import os
import socket
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

import segno
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth
from .barcode import code128_svg
from .db import Database
from .gst import STATES, amount_in_words, compute_bill, norm_code, r2

STATIC = Path(__file__).parent / "static"
COOKIE = "shop_session"


def today() -> str:
    return date.today().isoformat()


def fy_of(d: str) -> str:
    y, m = int(d[:4]), int(d[5:7])
    start = y if m >= 4 else y - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


# ---------------------------------------------------------------- models
class SetupIn(BaseModel):
    owner_name: str
    pin: str = Field(min_length=4, max_length=8)
    shop_name: str = ""


class LoginIn(BaseModel):
    name: str
    pin: str


class UserIn(BaseModel):
    name: str
    pin: Optional[str] = None
    role: str = "staff"
    active: bool = True


class PartyIn(BaseModel):
    kind: str
    name: str
    phone: str = ""
    gstin: str = ""
    state_code: str = ""
    address: str = ""
    opening_balance: float = 0


class BundleIn(BaseModel):
    code: Optional[str] = None
    purpose: str = ""
    fabric: str = ""
    color: str = ""
    pattern: str = ""
    grade: str = "regular"
    width: str = ""
    hsn: str = ""
    gst_rate: Optional[float] = None
    cost_per_m: float = 0
    price_per_m: float = 0
    length_m: float
    notes: str = ""


class BundlePatch(BaseModel):
    purpose: Optional[str] = None
    fabric: Optional[str] = None
    color: Optional[str] = None
    pattern: Optional[str] = None
    grade: Optional[str] = None
    width: Optional[str] = None
    hsn: Optional[str] = None
    gst_rate: Optional[float] = None
    cost_per_m: Optional[float] = None
    price_per_m: Optional[float] = None
    remaining_m: Optional[float] = None
    notes: Optional[str] = None


class PurchaseIn(BaseModel):
    supplier_id: int
    bill_no: str = ""
    bill_date: Optional[str] = None
    tax: float = 0
    paid: float = 0
    payment_mode: str = "cash"
    notes: str = ""
    bundles: List[BundleIn]


class SaleItemIn(BaseModel):
    bundle_id: int
    meters: Optional[float] = None
    whole: bool = False
    rate: Optional[float] = None


class SaleIn(BaseModel):
    customer_id: Optional[int] = None
    customer_name: str = ""
    customer_gstin: str = ""
    customer_state: str = ""
    sale_date: Optional[str] = None
    items: List[SaleItemIn]
    discount: float = 0
    paid: Optional[float] = None
    payment_mode: str = "cash"


class PaymentIn(BaseModel):
    party_id: int
    amount: float
    mode: str = "cash"
    note: str = ""
    pay_date: Optional[str] = None


# ---------------------------------------------------------------- app
def create_app(db_path: str, backup_dir: Optional[str] = None) -> FastAPI:
    db = Database(db_path)
    app = FastAPI(title="Cloth Shop", docs_url=None, redoc_url=None)
    app.state.db = db
    app.state.backup_dir = backup_dir or str(Path(db_path).parent / "backups")

    # ------------------------------------------------------------ auth helpers
    def current_user(request: Request):
        token = request.cookies.get(COOKIE)
        if not token:
            raise HTTPException(401, "login required")
        u = db.one(
            "SELECT u.id, u.name, u.role FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token = ? AND u.active = 1",
            (token,),
        )
        if not u:
            raise HTTPException(401, "login required")
        return u

    def owner(user=Depends(current_user)):
        if user["role"] != "owner":
            raise HTTPException(403, "only the owner can do this")
        return user

    # ------------------------------------------------------------ setup/login
    @app.get("/api/status")
    def status():
        s = db.settings()
        return {
            "setup_needed": db.scalar("SELECT COUNT(*) FROM users") == 0,
            "shop_name": s["shop_name"],
            "users": [r["name"] for r in db.all("SELECT name FROM users WHERE active=1 ORDER BY name")],
        }

    @app.post("/api/setup")
    def setup(body: SetupIn, response: Response):
        if not body.pin.isdigit():
            raise HTTPException(400, "PIN must be digits")
        with db.tx() as c:
            if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                raise HTTPException(400, "already set up")
            uid = c.execute(
                "INSERT INTO users(name, pin_hash, role) VALUES (?,?, 'owner')",
                (body.owner_name.strip(), auth.hash_pin(body.pin)),
            ).lastrowid
            if body.shop_name.strip():
                c.execute("UPDATE settings SET value=? WHERE key='shop_name'", (body.shop_name.strip(),))
            token = auth.new_token()
            c.execute("INSERT INTO sessions(token, user_id) VALUES (?,?)", (token, uid))
        _set_cookie(response, token)
        return {"ok": True}

    @app.post("/api/login")
    def login(body: LoginIn, response: Response):
        u = db.one("SELECT * FROM users WHERE name = ? AND active = 1", (body.name.strip(),))
        if not u or not auth.check_pin(body.pin, u["pin_hash"]):
            raise HTTPException(401, "wrong name or PIN")
        token = auth.new_token()
        with db.tx() as c:
            c.execute("INSERT INTO sessions(token, user_id) VALUES (?,?)", (token, u["id"]))
        _set_cookie(response, token)
        return {"id": u["id"], "name": u["name"], "role": u["role"]}

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        token = request.cookies.get(COOKIE)
        if token:
            with db.tx() as c:
                c.execute("DELETE FROM sessions WHERE token=?", (token,))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        return user

    # ------------------------------------------------------------ users
    @app.get("/api/users")
    def list_users(user=Depends(owner)):
        return db.all("SELECT id, name, role, active, created_at FROM users ORDER BY name")

    @app.post("/api/users")
    def add_user(body: UserIn, user=Depends(owner)):
        if not body.pin or not body.pin.isdigit() or not 4 <= len(body.pin) <= 8:
            raise HTTPException(400, "PIN must be 4 to 8 digits")
        if body.role not in ("owner", "staff"):
            raise HTTPException(400, "bad role")
        if db.one("SELECT id FROM users WHERE name=?", (body.name.strip(),)):
            raise HTTPException(400, "name already used")
        with db.tx() as c:
            uid = c.execute(
                "INSERT INTO users(name, pin_hash, role, active) VALUES (?,?,?,?)",
                (body.name.strip(), auth.hash_pin(body.pin), body.role, int(body.active)),
            ).lastrowid
        return {"id": uid}

    @app.put("/api/users/{uid}")
    def edit_user(uid: int, body: UserIn, user=Depends(owner)):
        if uid == user["id"] and (body.role != "owner" or not body.active):
            raise HTTPException(400, "you can't remove your own owner access")
        with db.tx() as c:
            c.execute(
                "UPDATE users SET name=?, role=?, active=? WHERE id=?",
                (body.name.strip(), body.role, int(body.active), uid),
            )
            if body.pin:
                if not body.pin.isdigit() or not 4 <= len(body.pin) <= 8:
                    raise HTTPException(400, "PIN must be 4 to 8 digits")
                c.execute("UPDATE users SET pin_hash=? WHERE id=?", (auth.hash_pin(body.pin), uid))
            if not body.active:
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        return {"ok": True}

    # ------------------------------------------------------------ settings / meta
    @app.get("/api/settings")
    def get_settings(user=Depends(current_user)):
        s = db.settings()
        s["states"] = STATES
        return s

    @app.put("/api/settings")
    def put_settings(body: dict, user=Depends(owner)):
        allowed = {
            "shop_name", "shop_address", "shop_phone", "shop_gstin", "shop_state_code",
            "invoice_prefix", "prices_include_gst", "backup_dir", "default_gst_rate",
            "default_hsn", "code_prefixes",
        }
        with db.tx() as c:
            for k, v in body.items():
                if k in allowed:
                    c.execute("UPDATE settings SET value=? WHERE key=?", (str(v), k))
        return {"ok": True}

    @app.get("/api/meta")
    def meta(user=Depends(current_user)):
        out = {}
        for col in ("purpose", "fabric", "color", "pattern"):
            out[col] = [
                r["v"] for r in db.all(
                    f"SELECT DISTINCT {col} AS v FROM bundles WHERE {col} <> '' ORDER BY {col}"
                )
            ]
        out["states"] = STATES
        return out

    # ------------------------------------------------------------ bundles
    def _next_code(c, purpose: str) -> str:
        prefixes = json.loads(db.settings()["code_prefixes"])
        p = prefixes.get((purpose or "").lower(), prefixes.get("other", "X"))
        rows = c.execute("SELECT code_key FROM bundles WHERE code_key LIKE ?", (p + "%",)).fetchall()
        mx = 0
        for (k,) in rows:
            tail = k[len(p):]
            if tail.isdigit():
                mx = max(mx, int(tail))
        return f"{p}-{mx + 1:04d}"

    def _insert_bundle(c, b: BundleIn, purchase_id=None, supplier_id=None):
        s = db.settings()
        if b.length_m <= 0:
            raise HTTPException(400, "length must be more than 0")
        code = (b.code or "").strip().upper() or _next_code(c, b.purpose)
        key = norm_code(code)
        if not key:
            raise HTTPException(400, "bad code")
        if c.execute("SELECT 1 FROM bundles WHERE code_key=?", (key,)).fetchone():
            raise HTTPException(400, f"code {code} is already used")
        bid = c.execute(
            """INSERT INTO bundles(code, code_key, purchase_id, supplier_id, purpose, fabric, color,
               pattern, grade, width, hsn, gst_rate, cost_per_m, price_per_m, length_m, remaining_m, notes)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                code, key, purchase_id, supplier_id, b.purpose.strip().lower(), b.fabric.strip(),
                b.color.strip(), b.pattern.strip(), b.grade or "regular", b.width.strip(),
                b.hsn.strip() or s["default_hsn"],
                b.gst_rate if b.gst_rate is not None else float(s["default_gst_rate"]),
                r2(b.cost_per_m), r2(b.price_per_m), r2(b.length_m), r2(b.length_m), b.notes,
            ),
        ).lastrowid
        return bid, code

    @app.get("/api/next-code")
    def next_code(purpose: str = "", user=Depends(current_user)):
        with db.tx() as c:
            return {"code": _next_code(c, purpose)}

    @app.get("/api/bundles")
    def list_bundles(
        q: str = "", purpose: str = "", color: str = "", pattern: str = "", fabric: str = "",
        grade: str = "", in_stock: int = 1, limit: int = 200, user=Depends(current_user),
    ):
        where, args = [], []
        if in_stock:
            where.append("b.remaining_m > 0.001")
        for col, val in (("purpose", purpose), ("color", color), ("pattern", pattern),
                         ("fabric", fabric), ("grade", grade)):
            if val:
                where.append(f"LOWER(b.{col}) = LOWER(?)")
                args.append(val)
        if q:
            for word in q.split():
                like = f"%{word}%"
                where.append(
                    "(b.code_key LIKE ? OR b.purpose LIKE ? OR b.fabric LIKE ? OR b.color LIKE ? "
                    "OR b.pattern LIKE ? OR b.notes LIKE ? OR b.grade LIKE ?)"
                )
                args += [f"%{norm_code(word)}%", like, like, like, like, like, like]
        sql = (
            "SELECT b.*, p.name AS supplier_name FROM bundles b LEFT JOIN parties p ON p.id = b.supplier_id "
            + ("WHERE " + " AND ".join(where) if where else "")
            + " ORDER BY b.purpose, b.color, b.code LIMIT ?"
        )
        args.append(min(max(limit, 1), 1000))
        return db.all(sql, args)

    @app.get("/api/stock-summary")
    def stock_summary(user=Depends(current_user)):
        return db.all(
            "SELECT purpose, COUNT(*) AS bundles, ROUND(SUM(remaining_m),2) AS meters, "
            "ROUND(SUM(remaining_m*cost_per_m),2) AS value FROM bundles WHERE remaining_m > 0.001 "
            "GROUP BY purpose ORDER BY purpose"
        )

    @app.get("/api/bundles/by-code/{code}")
    def bundle_by_code(code: str, user=Depends(current_user)):
        b = db.one("SELECT * FROM bundles WHERE code_key=?", (norm_code(code),))
        if not b:
            raise HTTPException(404, "no bundle with this code")
        return b

    @app.get("/api/bundles/{bid}")
    def get_bundle(bid: int, user=Depends(current_user)):
        b = db.one(
            "SELECT b.*, p.name AS supplier_name FROM bundles b LEFT JOIN parties p ON p.id=b.supplier_id WHERE b.id=?",
            (bid,),
        )
        if not b:
            raise HTTPException(404, "not found")
        b["sales"] = db.all(
            "SELECT s.id, s.invoice_no, s.sale_date, s.customer_name, i.meters, i.rate "
            "FROM sale_items i JOIN sales s ON s.id=i.sale_id WHERE i.bundle_id=? AND s.cancelled=0 "
            "ORDER BY s.id DESC",
            (bid,),
        )
        return b

    @app.post("/api/bundles")
    def add_bundle(body: BundleIn, user=Depends(current_user)):
        with db.tx() as c:
            bid, code = _insert_bundle(c, body)
        return {"id": bid, "code": code}

    @app.patch("/api/bundles/{bid}")
    def edit_bundle(bid: int, body: BundlePatch, user=Depends(current_user)):
        fields = body.model_dump(exclude_none=True)
        if "remaining_m" in fields and user["role"] != "owner":
            raise HTTPException(403, "only the owner can correct stock length")
        if not fields:
            return {"ok": True}
        if "purpose" in fields:
            fields["purpose"] = fields["purpose"].strip().lower()
        sets = ", ".join(f"{k}=?" for k in fields)
        with db.tx() as c:
            c.execute(f"UPDATE bundles SET {sets} WHERE id=?", (*fields.values(), bid))
        return {"ok": True}

    # ------------------------------------------------------------ parties
    def _balance(pid: int, kind: str) -> float:
        p = db.one("SELECT opening_balance FROM parties WHERE id=?", (pid,))
        if not p:
            return 0
        if kind == "customer":
            billed = db.scalar("SELECT COALESCE(SUM(total),0) FROM sales WHERE customer_id=? AND cancelled=0", (pid,))
            paid = db.scalar("SELECT COALESCE(SUM(amount),0) FROM payments WHERE party_id=? AND direction='in'", (pid,))
        else:
            billed = db.scalar("SELECT COALESCE(SUM(total),0) FROM purchases WHERE supplier_id=?", (pid,))
            paid = db.scalar("SELECT COALESCE(SUM(amount),0) FROM payments WHERE party_id=? AND direction='out'", (pid,))
        return r2(p["opening_balance"] + billed - paid)

    @app.get("/api/parties")
    def list_parties(kind: str, q: str = "", user=Depends(current_user)):
        rows = db.all(
            "SELECT * FROM parties WHERE kind=? AND (name LIKE ? OR phone LIKE ?) ORDER BY name",
            (kind, f"%{q}%", f"%{q}%"),
        )
        for r in rows:
            r["balance"] = _balance(r["id"], kind)
        return rows

    @app.post("/api/parties")
    def add_party(body: PartyIn, user=Depends(current_user)):
        if body.kind not in ("customer", "supplier"):
            raise HTTPException(400, "bad kind")
        if not body.name.strip():
            raise HTTPException(400, "name required")
        with db.tx() as c:
            pid = c.execute(
                "INSERT INTO parties(kind, name, phone, gstin, state_code, address, opening_balance) VALUES (?,?,?,?,?,?,?)",
                (body.kind, body.name.strip(), body.phone.strip(), body.gstin.strip().upper(),
                 body.state_code or _state_from_gstin(body.gstin), body.address, r2(body.opening_balance)),
            ).lastrowid
        return {"id": pid}

    @app.put("/api/parties/{pid}")
    def edit_party(pid: int, body: PartyIn, user=Depends(current_user)):
        with db.tx() as c:
            c.execute(
                "UPDATE parties SET name=?, phone=?, gstin=?, state_code=?, address=?, opening_balance=? WHERE id=?",
                (body.name.strip(), body.phone.strip(), body.gstin.strip().upper(),
                 body.state_code or _state_from_gstin(body.gstin), body.address, r2(body.opening_balance), pid),
            )
        return {"ok": True}

    @app.get("/api/parties/{pid}")
    def party_ledger(pid: int, user=Depends(current_user)):
        p = db.one("SELECT * FROM parties WHERE id=?", (pid,))
        if not p:
            raise HTTPException(404, "not found")
        if p["kind"] == "customer":
            entries = db.all(
                "SELECT sale_date AS d, created_at AS t, 'sale' AS type, id AS ref_id, invoice_no AS ref, total AS debit, 0 AS credit "
                "FROM sales WHERE customer_id=? AND cancelled=0 "
                "UNION ALL SELECT pay_date, created_at, 'payment', id, mode || CASE WHEN note<>'' THEN ' - ' || note ELSE '' END, 0, amount "
                "FROM payments WHERE party_id=? AND direction='in' ORDER BY 1, 2",
                (pid, pid),
            )
        else:
            entries = db.all(
                "SELECT bill_date AS d, created_at AS t, 'purchase' AS type, id AS ref_id, bill_no AS ref, total AS debit, 0 AS credit "
                "FROM purchases WHERE supplier_id=? "
                "UNION ALL SELECT pay_date, created_at, 'payment', id, mode || CASE WHEN note<>'' THEN ' - ' || note ELSE '' END, 0, amount "
                "FROM payments WHERE party_id=? AND direction='out' ORDER BY 1, 2",
                (pid, pid),
            )
        bal = p["opening_balance"]
        for e in entries:
            bal = r2(bal + e["debit"] - e["credit"])
            e["balance"] = bal
        p["entries"] = entries
        p["balance"] = r2(bal)
        return p

    # ------------------------------------------------------------ purchases
    @app.post("/api/purchases")
    def add_purchase(body: PurchaseIn, user=Depends(current_user)):
        sup = db.one("SELECT * FROM parties WHERE id=? AND kind='supplier'", (body.supplier_id,))
        if not sup:
            raise HTTPException(400, "pick a supplier")
        if not body.bundles:
            raise HTTPException(400, "add at least one bundle")
        bill_date = body.bill_date or today()
        taxable = r2(sum(b.length_m * b.cost_per_m for b in body.bundles))
        total = r2(taxable + body.tax)
        created = []
        with db.tx() as c:
            pid = c.execute(
                "INSERT INTO purchases(supplier_id, bill_no, bill_date, taxable, tax, total, notes, created_by) VALUES (?,?,?,?,?,?,?,?)",
                (body.supplier_id, body.bill_no.strip(), bill_date, taxable, r2(body.tax), total, body.notes, user["id"]),
            ).lastrowid
            for b in body.bundles:
                bid, code = _insert_bundle(c, b, purchase_id=pid, supplier_id=body.supplier_id)
                created.append({"id": bid, "code": code})
            if body.paid > 0:
                c.execute(
                    "INSERT INTO payments(party_id, direction, pay_date, amount, mode, note, purchase_id, created_by) VALUES (?,?,?,?,?,?,?,?)",
                    (body.supplier_id, "out", bill_date, r2(body.paid), body.payment_mode, f"Bill {body.bill_no}".strip(), pid, user["id"]),
                )
        return {"id": pid, "total": total, "bundles": created}

    @app.get("/api/purchases")
    def list_purchases(frm: str = "", to: str = "", user=Depends(current_user)):
        return db.all(
            "SELECT pu.*, p.name AS supplier_name, (SELECT COUNT(*) FROM bundles b WHERE b.purchase_id=pu.id) AS bundle_count "
            "FROM purchases pu JOIN parties p ON p.id=pu.supplier_id WHERE pu.bill_date BETWEEN ? AND ? ORDER BY pu.bill_date DESC, pu.id DESC",
            (frm or "0000", to or "9999"),
        )

    @app.get("/api/purchases/{pid}")
    def get_purchase(pid: int, user=Depends(current_user)):
        pu = db.one(
            "SELECT pu.*, p.name AS supplier_name FROM purchases pu JOIN parties p ON p.id=pu.supplier_id WHERE pu.id=?",
            (pid,),
        )
        if not pu:
            raise HTTPException(404, "not found")
        pu["bundles"] = db.all("SELECT * FROM bundles WHERE purchase_id=? ORDER BY id", (pid,))
        return pu

    # ------------------------------------------------------------ sales
    def _prepare_sale(c, body: SaleIn):
        if not body.items:
            raise HTTPException(400, "add at least one item")
        s = db.settings()
        cust = None
        if body.customer_id:
            cust = db.one("SELECT * FROM parties WHERE id=? AND kind='customer'", (body.customer_id,))
            if not cust:
                raise HTTPException(400, "customer not found")
        cname = cust["name"] if cust else (body.customer_name.strip() or "Cash")
        cgstin = (cust["gstin"] if cust else body.customer_gstin.strip().upper())
        cstate = (cust["state_code"] if cust else body.customer_state) or _state_from_gstin(cgstin)
        shop_state = s["shop_state_code"]
        interstate = bool(cstate and shop_state and cstate != shop_state)
        lines = []
        used = {}
        for it in body.items:
            b = c.execute("SELECT * FROM bundles WHERE id=?", (it.bundle_id,)).fetchone()
            if not b:
                raise HTTPException(400, f"bundle {it.bundle_id} not found")
            left = b["remaining_m"] - used.get(b["id"], 0)
            meters = r2(left if it.whole else float(it.meters or 0))
            if meters <= 0:
                raise HTTPException(400, f"{b['code']}: enter meters")
            if meters > left + 0.001:
                raise HTTPException(400, f"{b['code']}: only {r2(left)} m left")
            used[b["id"]] = used.get(b["id"], 0) + meters
            rate = it.rate if it.rate is not None else b["price_per_m"]
            desc = " ".join(x for x in (b["fabric"], b["color"], b["pattern"]) if x) or b["purpose"]
            lines.append({
                "bundle_id": b["id"], "code": b["code"], "description": desc, "hsn": b["hsn"],
                "meters": meters, "rate": r2(rate), "gst_rate": b["gst_rate"],
            })
        bill = compute_bill(lines, interstate, s["prices_include_gst"] == "1", body.discount)
        bill["interstate"] = interstate
        return s, cust, cname, cgstin, cstate, interstate, bill

    @app.post("/api/sales/preview")
    def preview_sale(body: SaleIn, user=Depends(current_user)):
        with db.tx() as c:
            return _prepare_sale(c, body)[-1]

    @app.post("/api/sales")
    def add_sale(body: SaleIn, user=Depends(current_user)):
        sale_date = body.sale_date or today()
        with db.tx() as c:
            s, cust, cname, cgstin, cstate, interstate, bill = _prepare_sale(c, body)
            fy = fy_of(sale_date)
            seq_key = f"inv_seq_{fy}"
            row = c.execute("SELECT value FROM settings WHERE key=?", (seq_key,)).fetchone()
            seq = int(row[0]) if row else 1
            invoice_no = f"{s['invoice_prefix']}{fy}-{seq:04d}"
            c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (seq_key, str(seq + 1)))

            paid = bill["total"] if body.paid is None else min(r2(body.paid), bill["total"])
            if paid < bill["total"] - 0.001 and not cust:
                raise HTTPException(400, "for udhaar (credit), pick or add the customer first")
            sid = c.execute(
                """INSERT INTO sales(invoice_no, sale_date, customer_id, customer_name, customer_gstin, customer_state,
                   interstate, taxable, cgst, sgst, igst, discount, round_off, total, paid, payment_mode, created_by)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (invoice_no, sale_date, cust["id"] if cust else None, cname, cgstin, cstate, int(interstate),
                 bill["taxable"], bill["cgst"], bill["sgst"], bill["igst"], bill["discount"], bill["round_off"],
                 bill["total"], paid, body.payment_mode, user["id"]),
            ).lastrowid
            for ln in bill["lines"]:
                c.execute(
                    "INSERT INTO sale_items(sale_id, bundle_id, code, description, hsn, meters, rate, gst_rate, taxable, tax) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (sid, ln["bundle_id"], ln["code"], ln["description"], ln["hsn"], ln["meters"], ln["rate"],
                     ln["gst_rate"], ln["taxable"], ln["tax"]),
                )
                c.execute("UPDATE bundles SET remaining_m = ROUND(remaining_m - ?, 2) WHERE id=?", (ln["meters"], ln["bundle_id"]))
            if cust and paid > 0:
                c.execute(
                    "INSERT INTO payments(party_id, direction, pay_date, amount, mode, note, sale_id, created_by) VALUES (?,?,?,?,?,?,?,?)",
                    (cust["id"], "in", sale_date, paid, "cash" if body.payment_mode == "udhaar" else body.payment_mode,
                     f"Bill {invoice_no}", sid, user["id"]),
                )
        return {"id": sid, "invoice_no": invoice_no, "total": bill["total"]}

    @app.get("/api/sales")
    def list_sales(frm: str = "", to: str = "", customer_id: Optional[int] = None, user=Depends(current_user)):
        sql = ("SELECT s.*, u.name AS staff FROM sales s LEFT JOIN users u ON u.id=s.created_by "
               "WHERE s.sale_date BETWEEN ? AND ?")
        args = [frm or "0000", to or "9999"]
        if customer_id:
            sql += " AND s.customer_id=?"
            args.append(customer_id)
        return db.all(sql + " ORDER BY s.id DESC LIMIT 500", args)

    @app.get("/api/sales/{sid}")
    def get_sale(sid: int, user=Depends(current_user)):
        return _sale(sid)

    def _sale(sid: int):
        sale = db.one("SELECT s.*, u.name AS staff FROM sales s LEFT JOIN users u ON u.id=s.created_by WHERE s.id=?", (sid,))
        if not sale:
            raise HTTPException(404, "not found")
        sale["items"] = db.all("SELECT * FROM sale_items WHERE sale_id=? ORDER BY id", (sid,))
        return sale

    @app.post("/api/sales/{sid}/cancel")
    def cancel_sale(sid: int, user=Depends(owner)):
        sale = _sale(sid)
        if sale["cancelled"]:
            return {"ok": True}
        with db.tx() as c:
            c.execute("UPDATE sales SET cancelled=1 WHERE id=?", (sid,))
            for it in sale["items"]:
                if it["bundle_id"]:
                    c.execute("UPDATE bundles SET remaining_m = ROUND(remaining_m + ?, 2) WHERE id=?", (it["meters"], it["bundle_id"]))
            c.execute("DELETE FROM payments WHERE sale_id=?", (sid,))
        return {"ok": True}

    # ------------------------------------------------------------ payments
    @app.post("/api/payments")
    def add_payment(body: PaymentIn, user=Depends(current_user)):
        p = db.one("SELECT * FROM parties WHERE id=?", (body.party_id,))
        if not p:
            raise HTTPException(400, "not found")
        if body.amount <= 0:
            raise HTTPException(400, "amount must be more than 0")
        direction = "in" if p["kind"] == "customer" else "out"
        with db.tx() as c:
            pay_id = c.execute(
                "INSERT INTO payments(party_id, direction, pay_date, amount, mode, note, created_by) VALUES (?,?,?,?,?,?,?)",
                (p["id"], direction, body.pay_date or today(), r2(body.amount), body.mode, body.note, user["id"]),
            ).lastrowid
        return {"id": pay_id, "balance": _balance(p["id"], p["kind"])}

    @app.delete("/api/payments/{pay_id}")
    def delete_payment(pay_id: int, user=Depends(owner)):
        with db.tx() as c:
            c.execute("DELETE FROM payments WHERE id=? AND sale_id IS NULL AND purchase_id IS NULL", (pay_id,))
        return {"ok": True}

    # ------------------------------------------------------------ reports
    @app.get("/api/reports/daily")
    def daily(d: str = "", user=Depends(current_user)):
        d = d or today()
        sales = db.one(
            "SELECT COUNT(*) AS bills, COALESCE(SUM(total),0) AS total, COALESCE(SUM(paid),0) AS paid, "
            "COALESCE(SUM(cgst+sgst+igst),0) AS gst FROM sales WHERE sale_date=? AND cancelled=0",
            (d,),
        )
        meters = db.scalar(
            "SELECT COALESCE(SUM(i.meters),0) FROM sale_items i JOIN sales s ON s.id=i.sale_id WHERE s.sale_date=? AND s.cancelled=0",
            (d,),
        )
        by_mode = db.all(
            "SELECT CASE WHEN payment_mode='udhaar' THEN 'cash' ELSE payment_mode END AS mode, ROUND(SUM(paid),2) AS amount "
            "FROM sales WHERE sale_date=? AND cancelled=0 AND paid > 0 GROUP BY 1",
            (d,),
        )
        collected = db.scalar(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE pay_date=? AND direction='in' AND sale_id IS NULL", (d,)
        )
        paid_out = db.scalar("SELECT COALESCE(SUM(amount),0) FROM payments WHERE pay_date=? AND direction='out'", (d,))
        purchases = db.scalar("SELECT COALESCE(SUM(total),0) FROM purchases WHERE bill_date=?", (d,))
        cust_due = sum(r["balance"] for r in list_parties("customer", "", user) if r["balance"] > 0)
        sup_due = sum(r["balance"] for r in list_parties("supplier", "", user) if r["balance"] > 0)
        return {
            "date": d,
            "bills": sales["bills"],
            "sales_total": r2(sales["total"]),
            "received_at_sale": r2(sales["paid"]),
            "credit_given": r2(sales["total"] - sales["paid"]),
            "gst": r2(sales["gst"]),
            "meters_sold": r2(meters),
            "by_mode": by_mode,
            "udhaar_collected": r2(collected),
            "paid_to_suppliers": r2(paid_out),
            "purchases": r2(purchases),
            "customers_owe": r2(cust_due),
            "we_owe_suppliers": r2(sup_due),
        }

    def _gst_rows(frm, to):
        return db.all(
            "SELECT invoice_no, sale_date, customer_name, customer_gstin, customer_state, taxable, cgst, sgst, igst, total "
            "FROM sales WHERE cancelled=0 AND sale_date BETWEEN ? AND ? ORDER BY sale_date, id",
            (frm, to),
        )

    def _hsn_rows(frm, to):
        return db.all(
            "SELECT i.hsn, i.gst_rate, ROUND(SUM(i.meters),2) AS meters, ROUND(SUM(i.taxable),2) AS taxable, "
            "ROUND(SUM(i.tax),2) AS tax FROM sale_items i JOIN sales s ON s.id=i.sale_id "
            "WHERE s.cancelled=0 AND s.sale_date BETWEEN ? AND ? GROUP BY i.hsn, i.gst_rate ORDER BY i.hsn",
            (frm, to),
        )

    @app.get("/api/reports/gst")
    def gst_report(frm: str, to: str, user=Depends(current_user)):
        rows = _gst_rows(frm, to)
        b2b = [r for r in rows if r["customer_gstin"]]
        b2c = [r for r in rows if not r["customer_gstin"]]

        def tot(rs):
            return {k: r2(sum(r[k] for r in rs)) for k in ("taxable", "cgst", "sgst", "igst", "total")} | {"count": len(rs)}

        purchases = db.one(
            "SELECT COUNT(*) AS count, COALESCE(SUM(taxable),0) AS taxable, COALESCE(SUM(tax),0) AS tax, COALESCE(SUM(total),0) AS total "
            "FROM purchases WHERE bill_date BETWEEN ? AND ?",
            (frm, to),
        )
        return {"b2b": tot(b2b), "b2c": tot(b2c), "all": tot(rows), "hsn": _hsn_rows(frm, to),
                "purchases": purchases, "rows": rows}

    @app.get("/api/reports/gst.csv")
    def gst_csv(frm: str, to: str, kind: str = "sales", user=Depends(current_user)):
        buf = io.StringIO()
        w = csv.writer(buf)
        if kind == "hsn":
            w.writerow(["HSN", "GST %", "Quantity (MTR)", "Taxable value", "Tax"])
            for r in _hsn_rows(frm, to):
                w.writerow([r["hsn"], r["gst_rate"], r["meters"], r["taxable"], r["tax"]])
        elif kind == "purchases":
            w.writerow(["Bill date", "Bill no", "Supplier", "Supplier GSTIN", "Taxable", "Tax", "Total"])
            for r in db.all(
                "SELECT pu.*, p.name, p.gstin FROM purchases pu JOIN parties p ON p.id=pu.supplier_id "
                "WHERE bill_date BETWEEN ? AND ? ORDER BY bill_date", (frm, to)
            ):
                w.writerow([r["bill_date"], r["bill_no"], r["name"], r["gstin"], r["taxable"], r["tax"], r["total"]])
        else:
            w.writerow(["Invoice no", "Date", "Customer", "Customer GSTIN", "Place of supply", "Taxable", "CGST", "SGST", "IGST", "Total"])
            for r in _gst_rows(frm, to):
                w.writerow([r["invoice_no"], r["sale_date"], r["customer_name"], r["customer_gstin"],
                            r["customer_state"], r["taxable"], r["cgst"], r["sgst"], r["igst"], r["total"]])
        data = buf.getvalue().encode("utf-8-sig")
        return Response(
            data, media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{kind}-{frm}-to-{to}.csv"'},
        )

    # ------------------------------------------------------------ backup
    def _backup_dir():
        return db.settings().get("backup_dir") or app.state.backup_dir

    @app.post("/api/backup")
    def backup_now(user=Depends(current_user)):
        try:
            path = db.backup(_backup_dir())
        except OSError as e:
            raise HTTPException(500, f"backup failed: {e}")
        return {"path": path}

    @app.get("/api/backup/download")
    def backup_download(user=Depends(owner)):
        path = db.backup(app.state.backup_dir)
        return FileResponse(path, filename=os.path.basename(path), media_type="application/octet-stream")

    # ------------------------------------------------------------ hub info
    @app.get("/api/hub-info")
    def hub_info(request: Request):
        port = request.url.port or 80
        urls = [f"http://{ip}:{port}" for ip in lan_ips()]
        return {"urls": urls, "qr": [segno.make(u).svg_inline(scale=5) for u in urls]}

    # ------------------------------------------------------------ printable pages
    @app.get("/invoice/{sid}", response_class=HTMLResponse)
    def invoice_page(sid: int, user=Depends(current_user)):
        return render_invoice(_sale(sid), db.settings())

    @app.get("/labels", response_class=HTMLResponse)
    def labels_page(ids: str = "", purchase_id: Optional[int] = None, user=Depends(current_user)):
        if purchase_id:
            rows = db.all("SELECT * FROM bundles WHERE purchase_id=? ORDER BY id", (purchase_id,))
        else:
            id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()]
            if not id_list:
                rows = []
            else:
                rows = db.all(f"SELECT * FROM bundles WHERE id IN ({','.join('?' * len(id_list))}) ORDER BY id", id_list)
        return render_labels(rows, db.settings())

    # ------------------------------------------------------------ static app
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return FileResponse(STATIC / "index.html")

    return app


def _set_cookie(response: Response, token: str):
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 180)


def _state_from_gstin(gstin: str) -> str:
    g = (gstin or "").strip()
    return g[:2] if len(g) >= 2 and g[:2].isdigit() else ""


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # No packet is sent; this only asks the OS which interface faces the LAN.
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    ips = {ip for ip in ips if not ip.startswith("127.")}
    return sorted(ips) or ["127.0.0.1"]


# ---------------------------------------------------------------- HTML renderers
def _e(x):
    return html.escape(str(x if x is not None else ""))


def _money(x):
    return f"{float(x):,.2f}"


def render_invoice(sale, s):
    state_name = STATES.get(sale["customer_state"] or s["shop_state_code"], "")
    rows = []
    for i, it in enumerate(sale["items"], 1):
        rows.append(
            f"<tr><td>{i}</td><td>{_e(it['description'])}<div class='small'>{_e(it['code'])}</div></td>"
            f"<td>{_e(it['hsn'])}</td><td class='r'>{it['meters']:.2f}</td><td class='r'>{_money(it['rate'])}</td>"
            f"<td class='r'>{it['gst_rate']:g}%</td><td class='r'>{_money(it['taxable'])}</td></tr>"
        )
    tax_rows = ""
    if sale["interstate"]:
        tax_rows += f"<tr><td>IGST</td><td class='r'>{_money(sale['igst'])}</td></tr>"
    else:
        tax_rows += f"<tr><td>CGST</td><td class='r'>{_money(sale['cgst'])}</td></tr>"
        tax_rows += f"<tr><td>SGST</td><td class='r'>{_money(sale['sgst'])}</td></tr>"
    if sale["discount"]:
        disc = f"<tr><td>Discount (included above)</td><td class='r'>-{_money(sale['discount'])}</td></tr>"
    else:
        disc = ""
    due = sale["total"] - sale["paid"]
    cancelled = "<div class='cancel'>CANCELLED</div>" if sale["cancelled"] else ""
    title = "TAX INVOICE" if s.get("shop_gstin") else "BILL"
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(sale['invoice_no'])}</title>
<style>
body{{font-family:Arial,Helvetica,sans-serif;margin:0;padding:16px;color:#111;font-size:13px}}
.wrap{{max-width:760px;margin:auto;border:1px solid #333;padding:14px;position:relative}}
h1{{margin:0;font-size:20px}} h2{{text-align:center;font-size:14px;margin:6px 0 10px;letter-spacing:1px}}
table{{width:100%;border-collapse:collapse}} th,td{{border:1px solid #999;padding:5px;vertical-align:top}}
th{{background:#eee}} .r{{text-align:right}} .small{{font-size:11px;color:#555}}
.top{{display:flex;justify-content:space-between;gap:12px}} .tot td{{border:none;padding:2px 5px}}
.grand{{font-size:16px;font-weight:bold}} .noprint{{text-align:center;margin:14px}}
.noprint button{{font-size:16px;padding:10px 18px;margin:4px}}
.cancel{{position:absolute;top:40%;left:20%;font-size:60px;color:rgba(200,0,0,.35);transform:rotate(-20deg)}}
@media print{{.noprint{{display:none}} body{{padding:0}} .wrap{{border:none}}}}
</style></head><body>
<div class="wrap">{cancelled}
<h2>{title}</h2>
<div class="top"><div><h1>{_e(s['shop_name'])}</h1><div>{_e(s['shop_address'])}</div>
<div>{('Phone: ' + _e(s['shop_phone'])) if s['shop_phone'] else ''}</div>
<div>{('GSTIN: ' + _e(s['shop_gstin'])) if s['shop_gstin'] else ''}</div></div>
<div class="r"><div><b>Invoice:</b> {_e(sale['invoice_no'])}</div><div><b>Date:</b> {_e(_fmt_date(sale['sale_date']))}</div>
<div><b>Place of supply:</b> {_e(state_name)} {_e(sale['customer_state'] or s['shop_state_code'])}</div></div></div>
<p><b>Bill to:</b> {_e(sale['customer_name'])}{('<br>GSTIN: ' + _e(sale['customer_gstin'])) if sale['customer_gstin'] else ''}</p>
<table><tr><th>#</th><th>Item</th><th>HSN</th><th class="r">Meters</th><th class="r">Rate</th><th class="r">GST</th><th class="r">Taxable</th></tr>
{''.join(rows)}</table>
<table class="tot" style="width:auto;margin-left:auto;margin-top:8px">
<tr><td>Taxable value</td><td class="r">{_money(sale['taxable'])}</td></tr>{disc}{tax_rows}
<tr><td>Round off</td><td class="r">{_money(sale['round_off'])}</td></tr>
<tr class="grand"><td>Total</td><td class="r">₹ {_money(sale['total'])}</td></tr>
<tr><td>Paid ({_e(sale['payment_mode'])})</td><td class="r">{_money(sale['paid'])}</td></tr>
{f"<tr><td><b>Balance due</b></td><td class='r'><b>{_money(due)}</b></td></tr>" if due > 0.009 else ''}
</table>
<p>{_e(amount_in_words(sale['total']))}</p>
<p class="small">Billed by {_e(sale.get('staff') or '')}. This is a computer generated invoice.</p>
</div>
<div class="noprint"><button onclick="window.print()">Print / Save PDF</button>
<button onclick="history.length>1?history.back():window.close()">Back</button></div>
</body></html>"""


def render_labels(rows, s):
    cells = []
    for b in rows:
        info = " · ".join(x for x in (b["purpose"], b["fabric"], b["color"], b["pattern"]) if x)
        cells.append(
            f"<div class='lab'><div class='code'>{_e(b['code'])}</div>{code128_svg(b['code'], module=1.6, height=40)}"
            f"<div class='info'>{_e(info)}</div><div class='info'>{b['length_m']:g} m · {_e(b['grade'])}</div></div>"
        )
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Labels</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{{font-family:Arial,sans-serif;margin:8px}} .grid{{display:flex;flex-wrap:wrap;gap:6px}}
.lab{{border:1px dashed #888;width:62mm;padding:4px;text-align:center;page-break-inside:avoid}}
.lab svg{{width:100%;height:14mm}} .code{{font-size:20px;font-weight:bold}} .info{{font-size:11px}}
.noprint{{margin:10px 0}} .noprint button{{font-size:16px;padding:8px 14px}}
@media print{{.noprint{{display:none}}}}</style></head><body>
<div class="noprint"><button onclick="window.print()">Print labels</button> {_e(s['shop_name'])} · {len(rows)} labels</div>
<div class="grid">{''.join(cells) or 'No bundles selected.'}</div></body></html>"""


def _fmt_date(d):
    try:
        return datetime.strptime(d, "%Y-%m-%d").strftime("%d-%m-%Y")
    except ValueError:
        return d
