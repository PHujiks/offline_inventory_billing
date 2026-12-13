"""SQLite storage. One file on the hub PC holds all shop data."""
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    pin_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'staff',      -- owner | staff
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS parties (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,                      -- customer | supplier
    name TEXT NOT NULL,
    phone TEXT DEFAULT '',
    gstin TEXT DEFAULT '',
    state_code TEXT DEFAULT '',
    address TEXT DEFAULT '',
    opening_balance REAL NOT NULL DEFAULT 0, -- customer: they owe us; supplier: we owe them
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_parties_kind ON parties(kind, name);

CREATE TABLE IF NOT EXISTS purchases (
    id INTEGER PRIMARY KEY,
    supplier_id INTEGER NOT NULL REFERENCES parties(id),
    bill_no TEXT DEFAULT '',
    bill_date TEXT NOT NULL,
    taxable REAL NOT NULL DEFAULT 0,
    tax REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    notes TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS bundles (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,               -- as written / printed, e.g. K-0123
    code_key TEXT NOT NULL UNIQUE,           -- normalised for lookup, e.g. K0123
    purchase_id INTEGER REFERENCES purchases(id),
    supplier_id INTEGER REFERENCES parties(id),
    purpose TEXT DEFAULT '',                 -- shirt, pant, kurta, ladies, other
    fabric TEXT DEFAULT '',                  -- cotton, linen, rayon ...
    color TEXT DEFAULT '',
    pattern TEXT DEFAULT '',                 -- plain, check, stripe, print ...
    grade TEXT DEFAULT 'regular',            -- premium | regular
    width TEXT DEFAULT '',
    hsn TEXT DEFAULT '',
    gst_rate REAL NOT NULL DEFAULT 5,
    cost_per_m REAL NOT NULL DEFAULT 0,
    price_per_m REAL NOT NULL DEFAULT 0,
    length_m REAL NOT NULL DEFAULT 0,
    remaining_m REAL NOT NULL DEFAULT 0,
    notes TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_bundles_remaining ON bundles(remaining_m);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY,
    invoice_no TEXT NOT NULL UNIQUE,
    sale_date TEXT NOT NULL,
    customer_id INTEGER REFERENCES parties(id),
    customer_name TEXT DEFAULT '',
    customer_gstin TEXT DEFAULT '',
    customer_state TEXT DEFAULT '',
    interstate INTEGER NOT NULL DEFAULT 0,
    taxable REAL NOT NULL DEFAULT 0,
    cgst REAL NOT NULL DEFAULT 0,
    sgst REAL NOT NULL DEFAULT 0,
    igst REAL NOT NULL DEFAULT 0,
    discount REAL NOT NULL DEFAULT 0,
    round_off REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    paid REAL NOT NULL DEFAULT 0,
    payment_mode TEXT DEFAULT 'cash',
    cancelled INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_sales_date ON sales(sale_date);

CREATE TABLE IF NOT EXISTS sale_items (
    id INTEGER PRIMARY KEY,
    sale_id INTEGER NOT NULL REFERENCES sales(id),
    bundle_id INTEGER REFERENCES bundles(id),
    code TEXT DEFAULT '',
    description TEXT DEFAULT '',
    hsn TEXT DEFAULT '',
    meters REAL NOT NULL,
    rate REAL NOT NULL,
    gst_rate REAL NOT NULL,
    taxable REAL NOT NULL,
    tax REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY,
    party_id INTEGER NOT NULL REFERENCES parties(id),
    direction TEXT NOT NULL,                 -- in (customer paid us) | out (we paid supplier)
    pay_date TEXT NOT NULL,
    amount REAL NOT NULL,
    mode TEXT DEFAULT 'cash',
    note TEXT DEFAULT '',
    sale_id INTEGER REFERENCES sales(id),
    purchase_id INTEGER REFERENCES purchases(id),
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_payments_party ON payments(party_id);

-- Customer returns (credit notes) against a bill.
CREATE TABLE IF NOT EXISTS returns (
    id INTEGER PRIMARY KEY,
    note_no TEXT NOT NULL UNIQUE,
    sale_id INTEGER NOT NULL REFERENCES sales(id),
    return_date TEXT NOT NULL,
    customer_id INTEGER REFERENCES parties(id),
    taxable REAL NOT NULL DEFAULT 0,
    cgst REAL NOT NULL DEFAULT 0,
    sgst REAL NOT NULL DEFAULT 0,
    igst REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL DEFAULT 0,
    refunded REAL NOT NULL DEFAULT 0,
    refund_mode TEXT DEFAULT 'cash',
    reason TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS return_items (
    id INTEGER PRIMARY KEY,
    return_id INTEGER NOT NULL REFERENCES returns(id),
    sale_item_id INTEGER NOT NULL REFERENCES sale_items(id),
    bundle_id INTEGER REFERENCES bundles(id),
    code TEXT DEFAULT '',
    description TEXT DEFAULT '',
    hsn TEXT DEFAULT '',
    meters REAL NOT NULL,
    rate REAL NOT NULL,
    gst_rate REAL NOT NULL,
    taxable REAL NOT NULL,
    tax REAL NOT NULL
);

-- Cloth sent back to a supplier (debit note).
CREATE TABLE IF NOT EXISTS supplier_returns (
    id INTEGER PRIMARY KEY,
    return_date TEXT NOT NULL,
    supplier_id INTEGER NOT NULL REFERENCES parties(id),
    bundle_id INTEGER NOT NULL REFERENCES bundles(id),
    meters REAL NOT NULL,
    amount REAL NOT NULL,
    tax REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL,
    note TEXT DEFAULT '',
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY,
    exp_date TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'other',
    amount REAL NOT NULL,
    mode TEXT DEFAULT 'cash',
    note TEXT DEFAULT '',
    deleted INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS stock_adjustments (
    id INTEGER PRIMARY KEY,
    bundle_id INTEGER NOT NULL REFERENCES bundles(id),
    change_m REAL NOT NULL,
    reason TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Every change anyone makes, so a wrong entry can always be traced.
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    user_id INTEGER,
    user_name TEXT DEFAULT '',
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    detail TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_at ON audit_log(at);
"""

# Columns added after the first version. Added on start if missing.
MIGRATIONS = [
    ("sales", "cancel_reason", "TEXT DEFAULT ''"),
    ("sales", "replaced_by", "INTEGER"),
    ("sales", "customer_phone", "TEXT DEFAULT ''"),
    ("purchases", "cancelled", "INTEGER NOT NULL DEFAULT 0"),
    ("payments", "deleted", "INTEGER NOT NULL DEFAULT 0"),
    ("payments", "return_id", "INTEGER"),
    ("bundles", "label_printed", "INTEGER NOT NULL DEFAULT 0"),
]


DEFAULT_SETTINGS = {
    "shop_name": "My Cloth Shop",
    "shop_address": "",
    "shop_phone": "",
    "shop_gstin": "",
    "shop_state_code": "",          # e.g. 09 for Uttar Pradesh
    "invoice_prefix": "INV",
    "next_invoice_no": "1",
    "prices_include_gst": "0",
    "backup_dir": "",
    "default_gst_rate": "5",
    "default_hsn": "5208",
    "bill_size": "a4",
    "code_prefixes": '{"shirt":"S","pant":"P","kurta":"K","ladies":"L","other":"X"}',
}

_lock = threading.RLock()


class Database:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._open()

    def _open(self):
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        for table, col, decl in MIGRATIONS:
            cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if col not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        for k, v in DEFAULT_SETTINGS.items():
            self.conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))

    def restore_from(self, src_path: str):
        """Replace all data with a backup file. Caller makes a safety backup first."""
        check = sqlite3.connect(src_path)
        try:
            tables = {r[0] for r in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"bundles", "sales", "parties", "users"} <= tables:
                raise ValueError("this is not a shop backup file")
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("backup file is damaged")
        finally:
            check.close()
        with _lock:
            src = sqlite3.connect(src_path)
            src.backup(self.conn)
            src.close()
            self.conn.close()
            self._open()

    # All writes go through a single lock so several phones can't interleave a sale.
    def tx(self):
        return _Tx(self.conn)

    def all(self, sql, args=()):
        with _lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        with _lock:
            r = self.conn.execute(sql, args).fetchone()
            return dict(r) if r else None

    def scalar(self, sql, args=()):
        with _lock:
            r = self.conn.execute(sql, args).fetchone()
            return r[0] if r else None

    def settings(self):
        return {r["key"]: r["value"] for r in self.all("SELECT key, value FROM settings")}

    def backup(self, dest_dir: str) -> str:
        Path(dest_dir).mkdir(parents=True, exist_ok=True)
        name = f"shop-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
        dest = os.path.join(dest_dir, name)
        with _lock:
            out = sqlite3.connect(dest)
            self.conn.backup(out)
            out.close()
        return dest

    def close(self):
        self.conn.close()


class _Tx:
    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        _lock.acquire()
        self.conn.execute("BEGIN IMMEDIATE")
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.conn.execute("COMMIT")
            else:
                self.conn.execute("ROLLBACK")
        finally:
            _lock.release()
        return False
