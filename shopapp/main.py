"""HTTP API. Runs on the shop PC; phones open it over the shop's own Wi-Fi."""
import csv
import io
import json
import os
import socket
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

import segno
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, importer
from .db import Database
from .gst import STATES, compute_bill, norm_code, r2
from .pages import render_invoice, render_labels

STATIC = Path(__file__).parent / "static"
COOKIE = "shop_session"
EXPENSE_CATEGORIES = ["salary", "rent", "electricity", "transport", "tea & food", "repairs", "other"]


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
    notes: Optional[str] = None


class AdjustIn(BaseModel):
    remaining_m: float
    reason: str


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
    customer_phone: str = ""
    customer_gstin: str = ""
    customer_state: str = ""
    sale_date: Optional[str] = None
    items: List[SaleItemIn]
    discount: float = 0
    paid: Optional[float] = None
    payment_mode: str = "cash"
    replaces_sale_id: Optional[int] = None


class CancelIn(BaseModel):
    reason: str = ""


class ReturnItemIn(BaseModel):
    sale_item_id: int
    meters: float


class ReturnIn(BaseModel):
    items: List[ReturnItemIn]
    refund: Optional[float] = None
    refund_mode: str = "cash"
    reason: str = ""


class SupplierReturnIn(BaseModel):
    bundle_id: int
    meters: float
    note: str = ""


class PaymentIn(BaseModel):
    party_id: int
    amount: float
    mode: str = "cash"
    note: str = ""
    pay_date: Optional[str] = None
    direction: Optional[str] = None  # leave empty: customer pays us / we pay supplier


class ExpenseIn(BaseModel):
    amount: float
    category: str = "other"
    mode: str = "cash"
    note: str = ""
    exp_date: Optional[str] = None


class ImportIn(BaseModel):
    csv: str
    commit: bool = False


class IdsIn(BaseModel):
    ids: List[int]


# ---------------------------------------------------------------- app
def create_app(db_path: str, backup_dir: Optional[str] = None, cert_dir: Optional[str] = None) -> FastAPI:
    db = Database(db_path)
    app = FastAPI(title="Cloth Shop", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db = db
    app.state.backup_dir = backup_dir or str(Path(db_path).parent / "backups")
    app.state.cert_dir = cert_dir
    app.state.http_port = None
    app.state.https_port = None
    app.state.launch_cmd = None

    # ------------------------------------------------------------ helpers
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

    def log(c, user, action, entity, entity_id=None, detail=None):
        c.execute(
            "INSERT INTO audit_log(user_id, user_name, action, entity, entity_id, detail) VALUES (?,?,?,?,?,?)",
            (user["id"] if user else None, user["name"] if user else "", action, entity, entity_id,
             json.dumps(detail, ensure_ascii=False, default=str) if detail is not None else ""),
        )

    def next_number(c, prefix_key_default, kind, d):
        """Running number per financial year, e.g. INV2627-0007 or CN2627-0002."""
        fy = fy_of(d)
        key = f"{kind}_seq_{fy}"
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        seq = int(row[0]) if row else 1
        c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (key, str(seq + 1)))
        return f"{prefix_key_default}{fy}-{seq:04d}"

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
        if not body.owner_name.strip():
            raise HTTPException(400, "enter the owner name")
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
            log(c, {"id": uid, "name": body.owner_name.strip()}, "setup", "shop")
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
            log(c, u, "login", "user", u["id"])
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

    def _check_pin(pin):
        if not pin or not pin.isdigit() or not 4 <= len(pin) <= 8:
            raise HTTPException(400, "PIN must be 4 to 8 digits")

    @app.post("/api/users")
    def add_user(body: UserIn, user=Depends(owner)):
        _check_pin(body.pin)
        if body.role not in ("owner", "staff"):
            raise HTTPException(400, "bad role")
        if not body.name.strip():
            raise HTTPException(400, "enter a name")
        if db.one("SELECT id FROM users WHERE name=?", (body.name.strip(),)):
            raise HTTPException(400, "name already used")
        with db.tx() as c:
            uid = c.execute(
                "INSERT INTO users(name, pin_hash, role, active) VALUES (?,?,?,?)",
                (body.name.strip(), auth.hash_pin(body.pin), body.role, int(body.active)),
            ).lastrowid
            log(c, user, "create", "user", uid, {"name": body.name, "role": body.role})
        return {"id": uid}

    @app.put("/api/users/{uid}")
    def edit_user(uid: int, body: UserIn, user=Depends(owner)):
        if uid == user["id"] and (body.role != "owner" or not body.active):
            raise HTTPException(400, "you can't remove your own owner access")
        if body.pin:
            _check_pin(body.pin)
        with db.tx() as c:
            c.execute("UPDATE users SET name=?, role=?, active=? WHERE id=?",
                      (body.name.strip(), body.role, int(body.active), uid))
            if body.pin:
                c.execute("UPDATE users SET pin_hash=? WHERE id=?", (auth.hash_pin(body.pin), uid))
            if not body.active or body.pin:
                c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            log(c, user, "edit", "user", uid, {"name": body.name, "role": body.role, "active": body.active,
                                               "pin_changed": bool(body.pin)})
        return {"ok": True}

    # ------------------------------------------------------------ settings / meta
    SETTING_KEYS = {
        "shop_name", "shop_address", "shop_phone", "shop_gstin", "shop_state_code", "invoice_prefix",
        "prices_include_gst", "backup_dir", "default_gst_rate", "default_hsn", "code_prefixes", "bill_size",
    }

    @app.get("/api/settings")
    def get_settings(user=Depends(current_user)):
        s = {k: v for k, v in db.settings().items() if "_seq_" not in k}
        s["states"] = STATES
        s["expense_categories"] = EXPENSE_CATEGORIES
        return s

    @app.put("/api/settings")
    def put_settings(body: dict, user=Depends(owner)):
        before = db.settings()
        changed = {}
        with db.tx() as c:
            for k, v in body.items():
                if k in SETTING_KEYS and str(v) != before.get(k):
                    c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (k, str(v)))
                    changed[k] = {"from": before.get(k), "to": str(v)}
            if changed:
                log(c, user, "edit", "settings", None, changed)
        return {"ok": True}

    @app.get("/api/meta")
    def meta(user=Depends(current_user)):
        out = {}
        for col in ("purpose", "fabric", "color", "pattern"):
            out[col] = [r["v"] for r in db.all(
                f"SELECT DISTINCT {col} AS v FROM bundles WHERE {col} <> '' ORDER BY {col}")]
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
            (code, key, purchase_id, supplier_id, (b.purpose or "other").strip().lower(), b.fabric.strip(),
             b.color.strip(), b.pattern.strip(), b.grade if b.grade in ("premium", "regular") else "regular",
             b.width.strip(), b.hsn.strip() or s["default_hsn"],
             b.gst_rate if b.gst_rate is not None else float(s["default_gst_rate"]),
             r2(b.cost_per_m), r2(b.price_per_m), r2(b.length_m), r2(b.length_m), b.notes),
        ).lastrowid
        return bid, code

    @app.get("/api/next-code")
    def next_code(purpose: str = "", user=Depends(current_user)):
        with db.tx() as c:
            return {"code": _next_code(c, purpose)}

    @app.get("/api/bundles")
    def list_bundles(q: str = "", purpose: str = "", color: str = "", pattern: str = "", fabric: str = "",
                     grade: str = "", in_stock: int = 1, small: int = 0, unprinted: int = 0, limit: int = 300,
                     user=Depends(current_user)):
        where, args = [], []
        if in_stock:
            where.append("b.remaining_m > 0.001")
        if small:
            where.append("b.remaining_m <= 3")
        if unprinted:
            where.append("b.label_printed = 0")
        for col, v in (("purpose", purpose), ("color", color), ("pattern", pattern), ("fabric", fabric), ("grade", grade)):
            if v:
                where.append(f"LOWER(b.{col}) = LOWER(?)")
                args.append(v)
        for word in q.split():
            like = f"%{word}%"
            where.append("(b.code_key LIKE ? OR b.purpose LIKE ? OR b.fabric LIKE ? OR b.color LIKE ? "
                         "OR b.pattern LIKE ? OR b.notes LIKE ? OR b.grade LIKE ?)")
            args += [f"%{norm_code(word)}%", like, like, like, like, like, like]
        sql = ("SELECT b.*, p.name AS supplier_name FROM bundles b LEFT JOIN parties p ON p.id = b.supplier_id "
               + ("WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY b.purpose, b.color, b.code LIMIT ?")
        args.append(min(max(limit, 1), 5000))
        return db.all(sql, args)

    @app.get("/api/stock-summary")
    def stock_summary(user=Depends(current_user)):
        return db.all(
            "SELECT purpose, COUNT(*) AS bundles, ROUND(SUM(remaining_m),2) AS meters, "
            "ROUND(SUM(remaining_m*cost_per_m),2) AS value FROM bundles WHERE remaining_m > 0.001 "
            "GROUP BY purpose ORDER BY purpose")

    @app.get("/api/bundles/by-code/{code}")
    def bundle_by_code(code: str, user=Depends(current_user)):
        key = norm_code(code)
        b = db.one("SELECT b.*, p.name AS supplier_name FROM bundles b LEFT JOIN parties p ON p.id=b.supplier_id "
                   "WHERE b.code_key=?", (key,))
        if not b:
            raise HTTPException(404, f"no bundle with code {code}")
        return b

    @app.get("/api/bundles/{bid}")
    def get_bundle(bid: int, user=Depends(current_user)):
        b = db.one("SELECT b.*, p.name AS supplier_name FROM bundles b LEFT JOIN parties p ON p.id=b.supplier_id "
                   "WHERE b.id=?", (bid,))
        if not b:
            raise HTTPException(404, "not found")
        b["history"] = db.all(
            "SELECT 'sale' AS type, s.id AS ref_id, s.invoice_no AS ref, s.sale_date AS d, s.customer_name AS who, -i.meters AS meters "
            "FROM sale_items i JOIN sales s ON s.id=i.sale_id WHERE i.bundle_id=? AND s.cancelled=0 "
            "UNION ALL SELECT 'return', r.sale_id, r.note_no, r.return_date, '', ri.meters FROM return_items ri "
            "JOIN returns r ON r.id=ri.return_id WHERE ri.bundle_id=? "
            "UNION ALL SELECT 'supplier_return', sr.id, '', sr.return_date, p.name, -sr.meters FROM supplier_returns sr "
            "JOIN parties p ON p.id=sr.supplier_id WHERE sr.bundle_id=? "
            "UNION ALL SELECT 'adjust', a.id, a.reason, substr(a.created_at,1,10), u.name, a.change_m FROM stock_adjustments a "
            "LEFT JOIN users u ON u.id=a.created_by WHERE a.bundle_id=? ORDER BY 4 DESC",
            (bid, bid, bid, bid))
        return b

    @app.post("/api/bundles")
    def add_bundle(body: BundleIn, user=Depends(current_user)):
        with db.tx() as c:
            bid, code = _insert_bundle(c, body)
            log(c, user, "create", "bundle", bid, {"code": code, "meters": body.length_m})
        return {"id": bid, "code": code}

    @app.patch("/api/bundles/{bid}")
    def edit_bundle(bid: int, body: BundlePatch, user=Depends(current_user)):
        before = db.one("SELECT * FROM bundles WHERE id=?", (bid,))
        if not before:
            raise HTTPException(404, "not found")
        fields = body.model_dump(exclude_none=True)
        if "purpose" in fields:
            fields["purpose"] = fields["purpose"].strip().lower()
        changes = {k: {"from": before[k], "to": v} for k, v in fields.items() if before[k] != v}
        if not changes:
            return {"ok": True}
        sets = ", ".join(f"{k}=?" for k in changes)
        with db.tx() as c:
            c.execute(f"UPDATE bundles SET {sets} WHERE id=?", (*[v["to"] for v in changes.values()], bid))
            log(c, user, "edit", "bundle", bid, {"code": before["code"], **changes})
        return {"ok": True}

    @app.post("/api/bundles/{bid}/adjust")
    def adjust_stock(bid: int, body: AdjustIn, user=Depends(owner)):
        """Correct meters left (damage, measuring difference, cut piece used). Reason is required."""
        if not body.reason.strip():
            raise HTTPException(400, "write a reason")
        if body.remaining_m < 0:
            raise HTTPException(400, "meters can't be negative")
        b = db.one("SELECT * FROM bundles WHERE id=?", (bid,))
        if not b:
            raise HTTPException(404, "not found")
        change = r2(body.remaining_m - b["remaining_m"])
        with db.tx() as c:
            c.execute("UPDATE bundles SET remaining_m=? WHERE id=?", (r2(body.remaining_m), bid))
            c.execute("INSERT INTO stock_adjustments(bundle_id, change_m, reason, created_by) VALUES (?,?,?,?)",
                      (bid, change, body.reason.strip(), user["id"]))
            log(c, user, "adjust", "bundle", bid, {"code": b["code"], "from": b["remaining_m"], "to": body.remaining_m,
                                                   "reason": body.reason})
        return {"ok": True}

    @app.post("/api/bundles/mark-printed")
    def mark_printed(body: IdsIn, user=Depends(current_user)):
        with db.tx() as c:
            c.executemany("UPDATE bundles SET label_printed=1 WHERE id=?", [(i,) for i in body.ids])
        return {"ok": True}

    # ------------------------------------------------------------ parties
    def _balance(pid: int) -> float:
        p = db.one("SELECT kind, opening_balance FROM parties WHERE id=?", (pid,))
        if not p:
            return 0
        pay_in = db.scalar("SELECT COALESCE(SUM(amount),0) FROM payments WHERE party_id=? AND direction='in' AND deleted=0", (pid,))
        pay_out = db.scalar("SELECT COALESCE(SUM(amount),0) FROM payments WHERE party_id=? AND direction='out' AND deleted=0", (pid,))
        if p["kind"] == "customer":
            billed = db.scalar("SELECT COALESCE(SUM(total),0) FROM sales WHERE customer_id=? AND cancelled=0", (pid,))
            returned = db.scalar("SELECT COALESCE(SUM(total),0) FROM returns WHERE customer_id=?", (pid,))
            return r2(p["opening_balance"] + billed - returned - pay_in + pay_out)
        billed = db.scalar("SELECT COALESCE(SUM(total),0) FROM purchases WHERE supplier_id=? AND cancelled=0", (pid,))
        returned = db.scalar("SELECT COALESCE(SUM(total),0) FROM supplier_returns WHERE supplier_id=?", (pid,))
        return r2(p["opening_balance"] + billed - returned - pay_out + pay_in)

    @app.get("/api/parties")
    def list_parties(kind: str, q: str = "", user=Depends(current_user)):
        rows = db.all("SELECT * FROM parties WHERE kind=? AND (name LIKE ? OR phone LIKE ?) ORDER BY name",
                      (kind, f"%{q}%", f"%{q}%"))
        for r in rows:
            r["balance"] = _balance(r["id"])
        return rows

    def _party_values(body: PartyIn):
        name = body.name.strip()
        if not name:
            raise HTTPException(400, "name required")
        gstin = body.gstin.strip().upper()
        if gstin and len(gstin) != 15:
            raise HTTPException(400, "GSTIN must be 15 characters")
        return (name, body.phone.strip(), gstin, body.state_code or _state_from_gstin(gstin), body.address.strip(),
                r2(body.opening_balance))

    @app.post("/api/parties")
    def add_party(body: PartyIn, user=Depends(current_user)):
        if body.kind not in ("customer", "supplier"):
            raise HTTPException(400, "bad kind")
        vals = _party_values(body)
        with db.tx() as c:
            if c.execute("SELECT 1 FROM parties WHERE kind=? AND LOWER(name)=LOWER(?) AND phone=?",
                         (body.kind, vals[0], vals[1])).fetchone():
                raise HTTPException(400, f"{vals[0]} is already saved")
            pid = c.execute("INSERT INTO parties(kind, name, phone, gstin, state_code, address, opening_balance) "
                            "VALUES (?,?,?,?,?,?,?)", (body.kind, *vals)).lastrowid
            log(c, user, "create", body.kind, pid, {"name": vals[0], "opening_balance": vals[5]})
        return {"id": pid}

    @app.put("/api/parties/{pid}")
    def edit_party(pid: int, body: PartyIn, user=Depends(current_user)):
        before = db.one("SELECT * FROM parties WHERE id=?", (pid,))
        if not before:
            raise HTTPException(404, "not found")
        vals = _party_values(body)
        if vals[5] != before["opening_balance"] and user["role"] != "owner":
            raise HTTPException(403, "only the owner can change the old balance")
        with db.tx() as c:
            c.execute("UPDATE parties SET name=?, phone=?, gstin=?, state_code=?, address=?, opening_balance=? WHERE id=?",
                      (*vals, pid))
            cols = ("name", "phone", "gstin", "state_code", "address", "opening_balance")
            log(c, user, "edit", before["kind"], pid,
                {k: {"from": before[k], "to": v} for k, v in zip(cols, vals) if before[k] != v})
        return {"ok": True}

    @app.get("/api/parties/{pid}")
    def party_ledger(pid: int, user=Depends(current_user)):
        p = db.one("SELECT * FROM parties WHERE id=?", (pid,))
        if not p:
            raise HTTPException(404, "not found")
        pay = ("UNION ALL SELECT pay_date, created_at, 'payment_' || direction, id, mode || CASE WHEN note<>'' THEN ' · ' || note ELSE '' END, "
               "{out_debit}, {in_credit} FROM payments WHERE party_id=? AND deleted=0 ")
        if p["kind"] == "customer":
            sql = ("SELECT sale_date AS d, created_at AS t, 'sale' AS type, id AS ref_id, invoice_no AS ref, total AS debit, 0 AS credit "
                   "FROM sales WHERE customer_id=? AND cancelled=0 "
                   "UNION ALL SELECT return_date, created_at, 'return', sale_id, note_no, 0, total FROM returns WHERE customer_id=? "
                   + pay.format(out_debit="CASE WHEN direction='out' THEN amount ELSE 0 END",
                                in_credit="CASE WHEN direction='in' THEN amount ELSE 0 END")
                   + "ORDER BY 1, 2")
        else:
            sql = ("SELECT bill_date AS d, created_at AS t, 'purchase' AS type, id AS ref_id, bill_no AS ref, total AS debit, 0 AS credit "
                   "FROM purchases WHERE supplier_id=? AND cancelled=0 "
                   "UNION ALL SELECT return_date, created_at, 'supplier_return', bundle_id, note, 0, total FROM supplier_returns WHERE supplier_id=? "
                   + pay.format(out_debit="CASE WHEN direction='in' THEN amount ELSE 0 END",
                                in_credit="CASE WHEN direction='out' THEN amount ELSE 0 END")
                   + "ORDER BY 1, 2")
        entries = db.all(sql, (pid, pid, pid))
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
                c.execute("INSERT INTO payments(party_id, direction, pay_date, amount, mode, note, purchase_id, created_by) "
                          "VALUES (?,?,?,?,?,?,?,?)",
                          (body.supplier_id, "out", bill_date, r2(body.paid), body.payment_mode,
                           f"Bill {body.bill_no}".strip(), pid, user["id"]))
            log(c, user, "create", "purchase", pid, {"supplier": sup["name"], "bill_no": body.bill_no, "total": total,
                                                    "bundles": [x["code"] for x in created], "paid": body.paid})
        return {"id": pid, "total": total, "bundles": created}

    @app.get("/api/purchases")
    def list_purchases(frm: str = "", to: str = "", user=Depends(current_user)):
        return db.all(
            "SELECT pu.*, p.name AS supplier_name, (SELECT COUNT(*) FROM bundles b WHERE b.purchase_id=pu.id) AS bundle_count "
            "FROM purchases pu JOIN parties p ON p.id=pu.supplier_id WHERE pu.bill_date BETWEEN ? AND ? "
            "ORDER BY pu.bill_date DESC, pu.id DESC LIMIT 500", (frm or "0000", to or "9999"))

    @app.get("/api/purchases/{pid}")
    def get_purchase(pid: int, user=Depends(current_user)):
        pu = db.one("SELECT pu.*, p.name AS supplier_name FROM purchases pu JOIN parties p ON p.id=pu.supplier_id WHERE pu.id=?", (pid,))
        if not pu:
            raise HTTPException(404, "not found")
        pu["bundles"] = db.all("SELECT * FROM bundles WHERE purchase_id=? ORDER BY id", (pid,))
        return pu

    @app.post("/api/purchases/{pid}/cancel")
    def cancel_purchase(pid: int, body: CancelIn, user=Depends(owner)):
        """For a purchase entered by mistake. Only while none of its cloth has been sold or moved."""
        pu = get_purchase(pid, user)
        if pu["cancelled"]:
            return {"ok": True}
        for b in pu["bundles"]:
            if abs(b["remaining_m"] - b["length_m"]) > 0.001:
                raise HTTPException(400, f"{b['code']} has already been sold from. Use a supplier return instead.")
        with db.tx() as c:
            c.execute("UPDATE purchases SET cancelled=1, notes=notes || ? WHERE id=?", (f" [Cancelled: {body.reason}]", pid))
            for b in pu["bundles"]:
                c.execute("UPDATE bundles SET remaining_m=0 WHERE id=?", (b["id"],))
                c.execute("INSERT INTO stock_adjustments(bundle_id, change_m, reason, created_by) VALUES (?,?,?,?)",
                          (b["id"], -b["remaining_m"], f"Purchase cancelled: {body.reason}", user["id"]))
            c.execute("UPDATE payments SET deleted=1 WHERE purchase_id=?", (pid,))
            log(c, user, "cancel", "purchase", pid, {"bill_no": pu["bill_no"], "total": pu["total"], "reason": body.reason})
        return {"ok": True}

    @app.post("/api/supplier-returns")
    def supplier_return(body: SupplierReturnIn, user=Depends(current_user)):
        b = db.one("SELECT * FROM bundles WHERE id=?", (body.bundle_id,))
        if not b or not b["supplier_id"]:
            raise HTTPException(400, "this bundle has no supplier saved")
        if body.meters <= 0 or body.meters > b["remaining_m"] + 0.001:
            raise HTTPException(400, f"only {b['remaining_m']} m left in {b['code']}")
        amount = r2(body.meters * b["cost_per_m"])
        tax = r2(amount * b["gst_rate"] / 100)
        with db.tx() as c:
            rid = c.execute("INSERT INTO supplier_returns(return_date, supplier_id, bundle_id, meters, amount, tax, total, note, created_by) "
                            "VALUES (?,?,?,?,?,?,?,?,?)",
                            (today(), b["supplier_id"], b["id"], r2(body.meters), amount, tax, r2(amount + tax),
                             body.note or f"{b['code']} returned", user["id"])).lastrowid
            c.execute("UPDATE bundles SET remaining_m = ROUND(remaining_m - ?, 2) WHERE id=?", (r2(body.meters), b["id"]))
            log(c, user, "create", "supplier_return", rid, {"code": b["code"], "meters": body.meters, "total": amount + tax})
        return {"id": rid, "total": r2(amount + tax)}

    # ------------------------------------------------------------ sales
    def _restore_sale_stock(c, sale_id):
        for it in c.execute("SELECT bundle_id, meters FROM sale_items WHERE sale_id=?", (sale_id,)).fetchall():
            if it["bundle_id"]:
                c.execute("UPDATE bundles SET remaining_m = ROUND(remaining_m + ?, 2) WHERE id=?",
                          (it["meters"], it["bundle_id"]))
        c.execute("UPDATE payments SET deleted=1 WHERE sale_id=?", (sale_id,))

    def _can_change_sale(user, sale):
        if user["role"] == "owner":
            return
        if sale["created_by"] != user["id"] or sale["sale_date"] != today():
            raise HTTPException(403, "staff can only change their own bills from today. Ask the owner.")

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
        cphone = cust["phone"] if cust else body.customer_phone.strip()
        cgstin = cust["gstin"] if cust else body.customer_gstin.strip().upper()
        cstate = (cust["state_code"] if cust else body.customer_state) or _state_from_gstin(cgstin)
        shop_state = s["shop_state_code"]
        interstate = bool(cstate and shop_state and cstate != shop_state)
        lines, used = [], {}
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
            lines.append({"bundle_id": b["id"], "code": b["code"], "description": desc, "hsn": b["hsn"],
                          "meters": meters, "rate": r2(rate), "gst_rate": b["gst_rate"]})
        bill = compute_bill(lines, interstate, s["prices_include_gst"] == "1", body.discount)
        bill["interstate"] = interstate
        return s, cust, cname, cphone, cgstin, cstate, interstate, bill

    @app.post("/api/sales/preview")
    def preview_sale(body: SaleIn, user=Depends(current_user)):
        # Runs inside a transaction that is always rolled back, so an edit preview can
        # count the old bill's cloth as available without changing anything.
        try:
            with db.tx() as c:
                if body.replaces_sale_id:
                    _restore_sale_stock(c, body.replaces_sale_id)
                result = _prepare_sale(c, body)[-1]
                raise _Rollback(result)
        except _Rollback as r:
            return r.value

    @app.post("/api/sales")
    def add_sale(body: SaleIn, user=Depends(current_user)):
        sale_date = body.sale_date or today()
        old = None
        if body.replaces_sale_id:
            old = _sale(body.replaces_sale_id)
            _can_change_sale(user, old)
            if old["cancelled"]:
                raise HTTPException(400, "this bill was already cancelled")
            if old["returned"]:
                raise HTTPException(400, "this bill has a return against it and can't be edited. Cancel it instead.")
            sale_date = body.sale_date or old["sale_date"]
        with db.tx() as c:
            if old:
                _restore_sale_stock(c, old["id"])
            s, cust, cname, cphone, cgstin, cstate, interstate, bill = _prepare_sale(c, body)
            invoice_no = next_number(c, s["invoice_prefix"], "inv", sale_date)
            paid = bill["total"] if body.paid is None else min(max(r2(body.paid), 0), bill["total"])
            if paid < bill["total"] - 0.001 and not cust:
                raise HTTPException(400, "for udhaar (credit), pick or add the customer first")
            sid = c.execute(
                """INSERT INTO sales(invoice_no, sale_date, customer_id, customer_name, customer_phone, customer_gstin, customer_state,
                   interstate, taxable, cgst, sgst, igst, discount, round_off, total, paid, payment_mode, created_by)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (invoice_no, sale_date, cust["id"] if cust else None, cname, cphone, cgstin, cstate, int(interstate),
                 bill["taxable"], bill["cgst"], bill["sgst"], bill["igst"], bill["discount"], bill["round_off"],
                 bill["total"], paid, body.payment_mode, user["id"]),
            ).lastrowid
            for ln in bill["lines"]:
                c.execute("INSERT INTO sale_items(sale_id, bundle_id, code, description, hsn, meters, rate, gst_rate, taxable, tax) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (sid, ln["bundle_id"], ln["code"], ln["description"], ln["hsn"], ln["meters"], ln["rate"],
                           ln["gst_rate"], ln["taxable"], ln["tax"]))
                c.execute("UPDATE bundles SET remaining_m = ROUND(remaining_m - ?, 2) WHERE id=?", (ln["meters"], ln["bundle_id"]))
            if cust and paid > 0:
                c.execute("INSERT INTO payments(party_id, direction, pay_date, amount, mode, note, sale_id, created_by) "
                          "VALUES (?,?,?,?,?,?,?,?)",
                          (cust["id"], "in", sale_date, paid, "cash" if body.payment_mode == "udhaar" else body.payment_mode,
                           f"Bill {invoice_no}", sid, user["id"]))
            summary = {"invoice_no": invoice_no, "customer": cname, "total": bill["total"], "paid": paid,
                       "items": [f"{ln['code']} {ln['meters']}m @{ln['rate']}" for ln in bill["lines"]]}
            if old:
                c.execute("UPDATE sales SET cancelled=1, replaced_by=?, cancel_reason=? WHERE id=?",
                          (sid, f"Edited, new bill {invoice_no}", old["id"]))
                log(c, user, "edit", "sale", sid, {"old_bill": old["invoice_no"], "old_total": old["total"], **summary})
            else:
                log(c, user, "create", "sale", sid, summary)
        return {"id": sid, "invoice_no": invoice_no, "total": bill["total"]}

    @app.get("/api/sales")
    def list_sales(frm: str = "", to: str = "", customer_id: Optional[int] = None, q: str = "", user=Depends(current_user)):
        sql = ("SELECT s.*, u.name AS staff FROM sales s LEFT JOIN users u ON u.id=s.created_by "
               "WHERE s.sale_date BETWEEN ? AND ?")
        args = [frm or "0000", to or "9999"]
        if customer_id:
            sql += " AND s.customer_id=?"
            args.append(customer_id)
        if q:
            sql += " AND (s.invoice_no LIKE ? OR s.customer_name LIKE ? OR s.customer_phone LIKE ?)"
            args += [f"%{q}%"] * 3
        return db.all(sql + " ORDER BY s.id DESC LIMIT 500", args)

    def _sale(sid: int):
        sale = db.one("SELECT s.*, u.name AS staff FROM sales s LEFT JOIN users u ON u.id=s.created_by WHERE s.id=?", (sid,))
        if not sale:
            raise HTTPException(404, "not found")
        sale["items"] = db.all("SELECT * FROM sale_items WHERE sale_id=? ORDER BY id", (sid,))
        for it in sale["items"]:
            it["returned_m"] = db.scalar("SELECT COALESCE(SUM(meters),0) FROM return_items WHERE sale_item_id=?", (it["id"],))
        sale["returns"] = db.all("SELECT id, note_no, return_date, total, refunded FROM returns WHERE sale_id=? ORDER BY id", (sid,))
        sale["returned"] = r2(sum(r["total"] for r in sale["returns"]))
        return sale

    @app.get("/api/sales/{sid}")
    def get_sale(sid: int, user=Depends(current_user)):
        return _sale(sid)

    @app.post("/api/sales/{sid}/cancel")
    def cancel_sale(sid: int, body: CancelIn, user=Depends(current_user)):
        sale = _sale(sid)
        _can_change_sale(user, sale)
        if sale["cancelled"]:
            return {"ok": True}
        if sale["returns"]:
            raise HTTPException(400, "this bill has a return against it and can't be cancelled")
        if not body.reason.strip():
            raise HTTPException(400, "write why the bill is cancelled")
        with db.tx() as c:
            _restore_sale_stock(c, sid)
            c.execute("UPDATE sales SET cancelled=1, cancel_reason=? WHERE id=?", (body.reason.strip(), sid))
            log(c, user, "cancel", "sale", sid, {"invoice_no": sale["invoice_no"], "total": sale["total"], "reason": body.reason})
        return {"ok": True}

    # ------------------------------------------------------------ customer returns (credit notes)
    @app.post("/api/sales/{sid}/return")
    def sale_return(sid: int, body: ReturnIn, user=Depends(current_user)):
        sale = _sale(sid)
        if sale["cancelled"]:
            raise HTTPException(400, "this bill is cancelled")
        items = {it["id"]: it for it in sale["items"]}
        lines = []
        for r in body.items:
            if r.meters <= 0:
                continue
            it = items.get(r.sale_item_id)
            if not it:
                raise HTTPException(400, "item is not on this bill")
            can = r2(it["meters"] - it["returned_m"])
            if r.meters > can + 0.001:
                raise HTTPException(400, f"{it['code']}: only {can} m can be returned")
            lines.append({"sale_item_id": it["id"], "bundle_id": it["bundle_id"], "code": it["code"],
                          "description": it["description"], "hsn": it["hsn"], "meters": r2(r.meters),
                          "rate": it["rate"], "gst_rate": it["gst_rate"],
                          # same value per meter as on the bill, so discounts carry over
                          "taxable": r2(it["taxable"] * r.meters / it["meters"])})
        if not lines:
            raise HTTPException(400, "enter meters to return")
        taxable = cgst = sgst = igst = 0.0
        for ln in lines:
            if sale["interstate"]:
                t = r2(ln["taxable"] * ln["gst_rate"] / 100)
                igst += t
            else:
                h = r2(ln["taxable"] * ln["gst_rate"] / 200)
                t = h * 2
                cgst += h
                sgst += h
            ln["tax"] = r2(t)
            taxable += ln["taxable"]
        total = r2(taxable + cgst + sgst + igst)
        if body.refund is None:
            # Walk-in: money goes back. Saved customer: reduce what they owe first, refund the rest.
            if sale["customer_id"]:
                owes = _balance(sale["customer_id"])
                refund = r2(max(0.0, total - max(0.0, owes)))
            else:
                refund = total
        else:
            refund = min(r2(body.refund), total)
        if not sale["customer_id"] and refund < total - 0.009:
            raise HTTPException(400, "for a walk-in customer the full amount must be refunded")
        with db.tx() as c:
            note_no = next_number(c, "CN", "cn", today())
            rid = c.execute(
                "INSERT INTO returns(note_no, sale_id, return_date, customer_id, taxable, cgst, sgst, igst, total, refunded, refund_mode, reason, created_by) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (note_no, sid, today(), sale["customer_id"], r2(taxable), r2(cgst), r2(sgst), r2(igst), total, refund,
                 body.refund_mode, body.reason.strip(), user["id"])).lastrowid
            for ln in lines:
                c.execute("INSERT INTO return_items(return_id, sale_item_id, bundle_id, code, description, hsn, meters, rate, gst_rate, taxable, tax) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (rid, ln["sale_item_id"], ln["bundle_id"], ln["code"], ln["description"], ln["hsn"], ln["meters"],
                           ln["rate"], ln["gst_rate"], ln["taxable"], ln["tax"]))
                if ln["bundle_id"]:
                    c.execute("UPDATE bundles SET remaining_m = ROUND(remaining_m + ?, 2) WHERE id=?", (ln["meters"], ln["bundle_id"]))
            if sale["customer_id"] and refund > 0:
                c.execute("INSERT INTO payments(party_id, direction, pay_date, amount, mode, note, return_id, created_by) "
                          "VALUES (?,?,?,?,?,?,?,?)",
                          (sale["customer_id"], "out", today(), refund, body.refund_mode, f"Refund {note_no}", rid, user["id"]))
            log(c, user, "create", "return", rid, {"note_no": note_no, "bill": sale["invoice_no"], "total": total,
                                                  "refund": refund, "items": [f"{l['code']} {l['meters']}m" for l in lines]})
        return {"id": rid, "note_no": note_no, "total": total, "refunded": refund}

    def _return(rid: int):
        r = db.one("SELECT r.*, u.name AS staff FROM returns r LEFT JOIN users u ON u.id=r.created_by WHERE r.id=?", (rid,))
        if not r:
            raise HTTPException(404, "not found")
        r["items"] = db.all("SELECT * FROM return_items WHERE return_id=?", (rid,))
        return r

    # ------------------------------------------------------------ payments
    @app.post("/api/payments")
    def add_payment(body: PaymentIn, user=Depends(current_user)):
        p = db.one("SELECT * FROM parties WHERE id=?", (body.party_id,))
        if not p:
            raise HTTPException(400, "not found")
        if body.amount <= 0:
            raise HTTPException(400, "amount must be more than 0")
        direction = body.direction or ("in" if p["kind"] == "customer" else "out")
        if direction not in ("in", "out"):
            raise HTTPException(400, "bad direction")
        with db.tx() as c:
            pay_id = c.execute("INSERT INTO payments(party_id, direction, pay_date, amount, mode, note, created_by) VALUES (?,?,?,?,?,?,?)",
                               (p["id"], direction, body.pay_date or today(), r2(body.amount), body.mode, body.note, user["id"])).lastrowid
            log(c, user, "create", "payment", pay_id, {"party": p["name"], "direction": direction, "amount": body.amount, "mode": body.mode})
        return {"id": pay_id, "balance": _balance(p["id"])}

    @app.delete("/api/payments/{pay_id}")
    def delete_payment(pay_id: int, user=Depends(owner)):
        pay = db.one("SELECT p.*, pa.name FROM payments p JOIN parties pa ON pa.id=p.party_id WHERE p.id=?", (pay_id,))
        if not pay:
            raise HTTPException(404, "not found")
        if pay["sale_id"] or pay["purchase_id"] or pay["return_id"]:
            raise HTTPException(400, "this payment belongs to a bill; edit or cancel the bill instead")
        with db.tx() as c:
            c.execute("UPDATE payments SET deleted=1 WHERE id=?", (pay_id,))
            log(c, user, "delete", "payment", pay_id, {"party": pay["name"], "amount": pay["amount"], "date": pay["pay_date"]})
        return {"ok": True}

    # ------------------------------------------------------------ expenses
    @app.get("/api/expenses")
    def list_expenses(frm: str = "", to: str = "", user=Depends(current_user)):
        return db.all("SELECT e.*, u.name AS staff FROM expenses e LEFT JOIN users u ON u.id=e.created_by "
                      "WHERE deleted=0 AND exp_date BETWEEN ? AND ? ORDER BY exp_date DESC, id DESC",
                      (frm or "0000", to or "9999"))

    @app.post("/api/expenses")
    def add_expense(body: ExpenseIn, user=Depends(current_user)):
        if body.amount <= 0:
            raise HTTPException(400, "amount must be more than 0")
        with db.tx() as c:
            eid = c.execute("INSERT INTO expenses(exp_date, category, amount, mode, note, created_by) VALUES (?,?,?,?,?,?)",
                            (body.exp_date or today(), body.category, r2(body.amount), body.mode, body.note, user["id"])).lastrowid
            log(c, user, "create", "expense", eid, body.model_dump())
        return {"id": eid}

    @app.delete("/api/expenses/{eid}")
    def delete_expense(eid: int, user=Depends(owner)):
        e = db.one("SELECT * FROM expenses WHERE id=?", (eid,))
        if not e:
            raise HTTPException(404, "not found")
        with db.tx() as c:
            c.execute("UPDATE expenses SET deleted=1 WHERE id=?", (eid,))
            log(c, user, "delete", "expense", eid, {"amount": e["amount"], "category": e["category"], "date": e["exp_date"]})
        return {"ok": True}

    # ------------------------------------------------------------ reports
    @app.get("/api/reports/daily")
    def daily(d: str = "", user=Depends(current_user)):
        d = d or today()
        one = lambda sql, *a: db.scalar(sql, a) or 0
        sales = db.one("SELECT COUNT(*) AS bills, COALESCE(SUM(total),0) AS total, COALESCE(SUM(paid),0) AS paid, "
                       "COALESCE(SUM(cgst+sgst+igst),0) AS gst FROM sales WHERE sale_date=? AND cancelled=0", (d,))
        meters = one("SELECT SUM(i.meters) FROM sale_items i JOIN sales s ON s.id=i.sale_id WHERE s.sale_date=? AND s.cancelled=0", d)
        by_mode = db.all(
            "SELECT CASE WHEN payment_mode='udhaar' THEN 'cash' ELSE payment_mode END AS mode, ROUND(SUM(paid),2) AS amount "
            "FROM sales WHERE sale_date=? AND cancelled=0 AND paid > 0 GROUP BY 1", (d,))
        collected = db.all(
            "SELECT p.mode, ROUND(SUM(p.amount),2) AS amount FROM payments p JOIN parties pa ON pa.id=p.party_id "
            "WHERE p.pay_date=? AND p.direction='in' AND p.sale_id IS NULL AND p.deleted=0 AND pa.kind='customer' GROUP BY p.mode", (d,))
        paid_out = db.all(
            "SELECT p.mode, ROUND(SUM(p.amount),2) AS amount FROM payments p JOIN parties pa ON pa.id=p.party_id "
            "WHERE p.pay_date=? AND p.direction='out' AND p.deleted=0 AND pa.kind='supplier' GROUP BY p.mode", (d,))
        refunds = db.all("SELECT refund_mode AS mode, ROUND(SUM(refunded),2) AS amount FROM returns WHERE return_date=? AND refunded>0 GROUP BY 1", (d,))
        expenses = db.all("SELECT mode, ROUND(SUM(amount),2) AS amount FROM expenses WHERE exp_date=? AND deleted=0 GROUP BY mode", (d,))
        exp_by_cat = db.all("SELECT category, ROUND(SUM(amount),2) AS amount FROM expenses WHERE exp_date=? AND deleted=0 GROUP BY category", (d,))
        returns_total = one("SELECT SUM(total) FROM returns WHERE return_date=?", d)
        purchases = one("SELECT SUM(total) FROM purchases WHERE bill_date=? AND cancelled=0", d)

        def cash(rows):
            return sum(r["amount"] for r in rows if r["mode"] == "cash")

        cash_in = cash(by_mode) + cash(collected)
        cash_out = cash(paid_out) + cash(refunds) + cash(expenses)
        custs = list_parties("customer", "", user)
        sups = list_parties("supplier", "", user)
        return {
            "date": d, "bills": sales["bills"], "sales_total": r2(sales["total"]),
            "received_at_sale": r2(sales["paid"]), "credit_given": r2(sales["total"] - sales["paid"]),
            "gst": r2(sales["gst"]), "meters_sold": r2(meters), "by_mode": by_mode,
            "udhaar_collected": r2(sum(r["amount"] for r in collected)),
            "paid_to_suppliers": r2(sum(r["amount"] for r in paid_out)),
            "refunds": r2(sum(r["amount"] for r in refunds)), "returns_total": r2(returns_total),
            "expenses": r2(sum(r["amount"] for r in expenses)), "expenses_by_category": exp_by_cat,
            "purchases": r2(purchases),
            "cash_in": r2(cash_in), "cash_out": r2(cash_out), "cash_net": r2(cash_in - cash_out),
            "customers_owe": r2(sum(r["balance"] for r in custs if r["balance"] > 0)),
            "we_owe_suppliers": r2(sum(r["balance"] for r in sups if r["balance"] > 0)),
        }

    def _gst_rows(frm, to):
        return db.all("SELECT invoice_no, sale_date, customer_name, customer_gstin, customer_state, taxable, cgst, sgst, igst, total, cancelled "
                      "FROM sales WHERE sale_date BETWEEN ? AND ? ORDER BY sale_date, id", (frm, to))

    def _note_rows(frm, to):
        return db.all("SELECT r.note_no, r.return_date, s.invoice_no, s.customer_name, s.customer_gstin, r.taxable, r.cgst, r.sgst, r.igst, r.total "
                      "FROM returns r JOIN sales s ON s.id=r.sale_id WHERE r.return_date BETWEEN ? AND ? ORDER BY r.return_date, r.id", (frm, to))

    def _hsn_rows(frm, to):
        return db.all(
            "SELECT hsn, gst_rate, ROUND(SUM(meters),2) AS meters, ROUND(SUM(taxable),2) AS taxable, ROUND(SUM(tax),2) AS tax FROM ("
            " SELECT i.hsn, i.gst_rate, i.meters, i.taxable, i.tax FROM sale_items i JOIN sales s ON s.id=i.sale_id "
            "  WHERE s.cancelled=0 AND s.sale_date BETWEEN ? AND ?"
            " UNION ALL SELECT ri.hsn, ri.gst_rate, -ri.meters, -ri.taxable, -ri.tax FROM return_items ri JOIN returns r ON r.id=ri.return_id "
            "  WHERE r.return_date BETWEEN ? AND ?) GROUP BY hsn, gst_rate ORDER BY hsn", (frm, to, frm, to))

    @app.get("/api/reports/gst")
    def gst_report(frm: str, to: str, user=Depends(current_user)):
        rows = [r for r in _gst_rows(frm, to) if not r["cancelled"]]
        notes = _note_rows(frm, to)

        def tot(rs):
            return {k: r2(sum(r[k] for r in rs)) for k in ("taxable", "cgst", "sgst", "igst", "total")} | {"count": len(rs)}

        all_t, cn = tot(rows), tot(notes)
        net = {k: r2(all_t[k] - cn[k]) for k in ("taxable", "cgst", "sgst", "igst", "total")}
        purchases = db.one("SELECT COUNT(*) AS count, COALESCE(SUM(taxable),0) AS taxable, COALESCE(SUM(tax),0) AS tax, "
                           "COALESCE(SUM(total),0) AS total FROM purchases WHERE cancelled=0 AND bill_date BETWEEN ? AND ?", (frm, to))
        sret = db.one("SELECT COALESCE(SUM(tax),0) AS tax FROM supplier_returns WHERE return_date BETWEEN ? AND ?", (frm, to))
        cancelled = db.scalar("SELECT COUNT(*) FROM sales WHERE cancelled=1 AND sale_date BETWEEN ? AND ?", (frm, to))
        return {"b2b": tot([r for r in rows if r["customer_gstin"]]), "b2c": tot([r for r in rows if not r["customer_gstin"]]),
                "all": all_t, "credit_notes": cn, "net": net, "cancelled_bills": cancelled, "hsn": _hsn_rows(frm, to),
                "purchases": purchases, "input_tax": r2(purchases["tax"] - sret["tax"])}

    def _csv_response(name, header, rows):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        w.writerows(rows)
        return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})

    @app.get("/api/reports/gst.csv")
    def gst_csv(frm: str, to: str, kind: str = "sales", user=Depends(current_user)):
        if kind == "hsn":
            return _csv_response(f"hsn-{frm}-{to}", ["HSN", "GST %", "Quantity (MTR)", "Taxable value", "Tax"],
                                 [[r["hsn"], r["gst_rate"], r["meters"], r["taxable"], r["tax"]] for r in _hsn_rows(frm, to)])
        if kind == "purchases":
            rows = db.all("SELECT pu.*, p.name, p.gstin FROM purchases pu JOIN parties p ON p.id=pu.supplier_id "
                          "WHERE pu.cancelled=0 AND bill_date BETWEEN ? AND ? ORDER BY bill_date", (frm, to))
            return _csv_response(f"purchases-{frm}-{to}", ["Bill date", "Bill no", "Supplier", "Supplier GSTIN", "Taxable", "Tax", "Total"],
                                 [[r["bill_date"], r["bill_no"], r["name"], r["gstin"], r["taxable"], r["tax"], r["total"]] for r in rows])
        if kind == "credit_notes":
            return _csv_response(f"credit-notes-{frm}-{to}",
                                 ["Credit note", "Date", "Against invoice", "Customer", "Customer GSTIN", "Taxable", "CGST", "SGST", "IGST", "Total"],
                                 [[r["note_no"], r["return_date"], r["invoice_no"], r["customer_name"], r["customer_gstin"],
                                   r["taxable"], r["cgst"], r["sgst"], r["igst"], r["total"]] for r in _note_rows(frm, to)])
        return _csv_response(f"sales-{frm}-{to}",
                             ["Invoice no", "Date", "Customer", "Customer GSTIN", "Place of supply", "Taxable", "CGST", "SGST", "IGST", "Total", "Status"],
                             [[r["invoice_no"], r["sale_date"], r["customer_name"], r["customer_gstin"], r["customer_state"],
                               r["taxable"], r["cgst"], r["sgst"], r["igst"], r["total"], "Cancelled" if r["cancelled"] else ""]
                              for r in _gst_rows(frm, to)])

    @app.get("/api/export/{what}.csv")
    def export_csv(what: str, user=Depends(current_user)):
        if what == "stock":
            rows = list_bundles(in_stock=1, limit=5000, user=user)
            return _csv_response(f"stock-{today()}", ["Code", "Use", "Cloth", "Color", "Pattern", "Quality", "Width", "Meters left",
                                                      "Sell rate", "Cost rate", "Stock value (cost)", "Supplier"],
                                 [[b["code"], b["purpose"], b["fabric"], b["color"], b["pattern"], b["grade"], b["width"],
                                   b["remaining_m"], b["price_per_m"], b["cost_per_m"], r2(b["remaining_m"] * b["cost_per_m"]),
                                   b["supplier_name"] or ""] for b in rows])
        if what in ("customers", "suppliers"):
            rows = list_parties(what[:-1], "", user)
            return _csv_response(f"{what}-{today()}", ["Name", "Phone", "GSTIN", "Balance"],
                                 [[p["name"], p["phone"], p["gstin"], p["balance"]] for p in rows])
        raise HTTPException(404, "unknown export")

    # ------------------------------------------------------------ audit
    @app.get("/api/audit")
    def audit(limit: int = 200, entity: str = "", entity_id: Optional[int] = None, user=Depends(owner)):
        sql, args = "SELECT * FROM audit_log WHERE 1=1", []
        if entity:
            sql += " AND entity=?"
            args.append(entity)
        if entity_id is not None:
            sql += " AND entity_id=?"
            args.append(entity_id)
        rows = db.all(sql + " ORDER BY id DESC LIMIT ?", (*args, min(limit, 2000)))
        for r in rows:
            try:
                r["detail"] = json.loads(r["detail"]) if r["detail"] else None
            except ValueError:
                pass
        return rows

    # ------------------------------------------------------------ import (day one)
    @app.get("/api/import/template/{kind}.csv")
    def import_template(kind: str, user=Depends(current_user)):
        if kind not in importer.TEMPLATES:
            raise HTTPException(404, "unknown")
        return Response(importer.template_csv(kind).encode("utf-8-sig"), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{kind}-template.csv"'})

    @app.post("/api/import/{kind}")
    def import_data(kind: str, body: ImportIn, user=Depends(owner)):
        try:
            rows, errors = importer.parse(kind, body.csv)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if kind == "bundles":
            seen = {}
            for r in rows:
                if r["code"]:
                    k = norm_code(r["code"])
                    if k in seen:
                        errors.append(f"Row {r['_row']}: code {r['code']} is repeated (row {seen[k]})")
                    seen[k] = r["_row"]
                    if db.one("SELECT 1 FROM bundles WHERE code_key=?", (k,)):
                        errors.append(f"Row {r['_row']}: code {r['code']} is already in the app")
        else:
            pk = kind[:-1]
            for r in rows:
                if r["name"] and db.one("SELECT 1 FROM parties WHERE kind=? AND LOWER(name)=LOWER(?) AND phone=?", (pk, r["name"], r["phone"])):
                    errors.append(f"Row {r['_row']}: {r['name']} is already saved")
        preview = {"count": len(rows), "errors": errors, "rows": rows[:50]}
        if kind == "bundles":
            preview["meters"] = r2(sum(r["length_m"] for r in rows))
        else:
            preview["balance"] = r2(sum(r["opening_balance"] for r in rows))
        if not body.commit or errors:
            preview["saved"] = False
            return preview
        with db.tx() as c:
            created = 0
            if kind == "bundles":
                sup_ids = {}
                for r in rows:
                    sid = None
                    if r["supplier"]:
                        key = r["supplier"].lower()
                        if key not in sup_ids:
                            row = c.execute("SELECT id FROM parties WHERE kind='supplier' AND LOWER(name)=?", (key,)).fetchone()
                            sup_ids[key] = row[0] if row else c.execute(
                                "INSERT INTO parties(kind, name) VALUES ('supplier', ?)", (r["supplier"],)).lastrowid
                        sid = sup_ids[key]
                    b = BundleIn(**{k: v for k, v in r.items() if k in BundleIn.model_fields})
                    _insert_bundle(c, b, supplier_id=sid)
                    created += 1
            else:
                for r in rows:
                    c.execute("INSERT INTO parties(kind, name, phone, gstin, state_code, address, opening_balance) VALUES (?,?,?,?,?,?,?)",
                              (kind[:-1], r["name"], r["phone"], r["gstin"], r["state_code"] or _state_from_gstin(r["gstin"]),
                               r["address"], r2(r["opening_balance"])))
                    created += 1
            log(c, user, "import", kind, None, {"rows": created})
        preview["saved"] = True
        return preview

    # ------------------------------------------------------------ backup / restore
    def _backup_dirs():
        dirs = [app.state.backup_dir]
        extra = db.settings().get("backup_dir")
        if extra:
            dirs.append(extra)
        return dirs

    @app.post("/api/backup")
    def backup_now(user=Depends(current_user)):
        saved, failed = [], []
        for d in _backup_dirs():
            try:
                saved.append(db.backup(d))
            except OSError as e:
                failed.append(f"{d}: {e}")
        if not saved:
            raise HTTPException(500, "backup failed: " + "; ".join(failed))
        return {"paths": saved, "failed": failed}

    @app.get("/api/backups")
    def list_backups(user=Depends(owner)):
        out = []
        for d in _backup_dirs():
            if os.path.isdir(d):
                for f in sorted(os.listdir(d), reverse=True):
                    if f.startswith("shop-backup-") and f.endswith(".db"):
                        p = os.path.join(d, f)
                        out.append({"path": p, "name": f, "size": os.path.getsize(p)})
        return out[:100]

    @app.get("/api/backup/download")
    def backup_download(user=Depends(owner)):
        path = db.backup(app.state.backup_dir)
        return FileResponse(path, filename=os.path.basename(path), media_type="application/octet-stream")

    @app.post("/api/restore")
    async def restore(request: Request, path: str = "", user=Depends(owner)):
        """Restore from an uploaded backup file, or from one listed in /api/backups."""
        if path:
            if not any(os.path.abspath(path).startswith(os.path.abspath(d)) for d in _backup_dirs()):
                raise HTTPException(400, "not a backup from this app")
            src = path
        else:
            data = await request.body()
            if not data.startswith(b"SQLite format 3"):
                raise HTTPException(400, "this is not a shop backup file")
            fd, src = tempfile.mkstemp(suffix=".db")
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        safety = db.backup(app.state.backup_dir)
        try:
            db.restore_from(src)
        except ValueError as e:
            raise HTTPException(400, str(e))
        with db.tx() as c:
            log(c, user, "restore", "backup", None, {"from": os.path.basename(src), "safety_copy": safety})
        return {"ok": True, "safety_copy": safety}

    # ------------------------------------------------------------ hub, certificate, autostart
    @app.get("/api/hub-info")
    def hub_info(request: Request):
        ips = lan_ips()
        hp, sp = app.state.http_port or request.url.port or 80, app.state.https_port
        secure = [f"https://{ip}:{sp}" for ip in ips] if sp else []
        plain = [f"http://{ip}:{hp}" for ip in ips]
        ca = [f"http://{ip}:{hp}/shop-ca.crt" for ip in ips] if app.state.cert_dir else []
        qr = lambda u: segno.make_qr(u).svg_inline(scale=5, dark="#111", light="#fff")
        return {"secure": [{"url": u, "qr": qr(u)} for u in secure], "plain": [{"url": u, "qr": qr(u)} for u in plain],
                "ca": [{"url": u, "qr": qr(u)} for u in ca], "is_secure": request.url.scheme == "https"}

    @app.get("/shop-ca.crt")
    def shop_ca():
        if not app.state.cert_dir:
            raise HTTPException(404, "secure mode is off")
        from .certs import CA_CRT
        return FileResponse(os.path.join(app.state.cert_dir, CA_CRT), media_type="application/x-x509-ca-cert",
                            filename="ClothShop-certificate.crt")

    def _startup_file():
        appdata = os.environ.get("APPDATA")
        if sys.platform != "win32" or not appdata:
            return None
        return os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs", "Startup", "ClothShop.cmd")

    @app.get("/api/autostart")
    def autostart_status(user=Depends(owner)):
        f = _startup_file()
        return {"supported": bool(f and app.state.launch_cmd), "enabled": bool(f and os.path.exists(f))}

    @app.post("/api/autostart")
    def autostart_set(body: dict, user=Depends(owner)):
        f = _startup_file()
        if not f or not app.state.launch_cmd:
            raise HTTPException(400, "only works on the shop's Windows PC")
        if body.get("enabled"):
            with open(f, "w") as fh:
                fh.write(f'@echo off\r\nstart "Cloth Shop" /min {app.state.launch_cmd} --no-browser\r\n')
        elif os.path.exists(f):
            os.remove(f)
        return autostart_status(user)

    # ------------------------------------------------------------ printable pages
    @app.get("/invoice/{sid}", response_class=HTMLResponse)
    def invoice_page(sid: int, size: str = "", user=Depends(current_user)):
        s = db.settings()
        return render_invoice(_sale(sid), s, size or s.get("bill_size", "a4"))

    @app.get("/credit-note/{rid}", response_class=HTMLResponse)
    def credit_note_page(rid: int, size: str = "", user=Depends(current_user)):
        s = db.settings()
        note = _return(rid)
        return render_invoice(_sale(note["sale_id"]), s, size or s.get("bill_size", "a4"), note=note)

    @app.get("/labels", response_class=HTMLResponse)
    def labels_page(ids: str = "", purchase_id: Optional[int] = None, unprinted: int = 0, layout: str = "a4",
                    user=Depends(current_user)):
        if purchase_id:
            rows = db.all("SELECT * FROM bundles WHERE purchase_id=? ORDER BY id", (purchase_id,))
        elif unprinted:
            rows = db.all("SELECT * FROM bundles WHERE label_printed=0 AND remaining_m > 0.001 ORDER BY code")
        else:
            id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()]
            rows = db.all(f"SELECT * FROM bundles WHERE id IN ({','.join('?' * len(id_list))}) ORDER BY code", id_list) if id_list else []
        return render_labels(rows, db.settings(), layout)

    # ------------------------------------------------------------ static app
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    return app


class _Rollback(Exception):
    def __init__(self, value):
        self.value = value


def _set_cookie(response: Response, token: str):
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", max_age=60 * 60 * 24 * 180)


def _state_from_gstin(gstin: str) -> str:
    g = (gstin or "").strip()
    return g[:2] if len(g) >= 2 and g[:2].isdigit() else ""


def lan_ips():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # No packet is sent; this only asks the OS which network card faces the LAN.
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
    ips = {ip for ip in ips if not ip.startswith(("127.", "169.254."))}
    return sorted(ips) or ["127.0.0.1"]
