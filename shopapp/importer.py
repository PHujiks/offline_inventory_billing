"""Day-one import from Excel/CSV: bundles already in the shop, customers with old
udhaar, and suppliers with old dues. Always checked first, then saved in one go."""
import csv
import io

TEMPLATES = {
    "bundles": ["code", "use", "cloth", "color", "pattern", "quality", "width", "meters", "sell_rate", "cost_rate",
                "hsn", "gst", "supplier", "notes"],
    "customers": ["name", "phone", "gstin", "state_code", "address", "udhaar"],
    "suppliers": ["name", "phone", "gstin", "state_code", "address", "we_owe"],
}

EXAMPLES = {
    "bundles": [["S-0101", "shirt", "Cotton", "Sky blue", "Check", "regular", '58"', "42", "120", "80", "5208", "5", "Surat Textiles", ""],
                ["", "kurta", "Rayon", "Maroon", "Print", "premium", '44"', "30", "180", "110", "5408", "5", "", "code left empty = app gives one"]],
    "customers": [["Sharma Tailors", "9876543210", "", "", "Main road", "4500"]],
    "suppliers": [["Surat Textiles", "9822000000", "24ABCDE1234F1Z5", "24", "Surat", "12000"]],
}

ALIASES = {
    "use": ["use", "purpose", "for", "category", "type"],
    "cloth": ["cloth", "fabric", "material"],
    "quality": ["quality", "grade", "premium"],
    "meters": ["meters", "metres", "length", "length_m", "mtr", "qty"],
    "sell_rate": ["sell_rate", "rate", "price", "selling_rate", "price_per_m"],
    "cost_rate": ["cost_rate", "cost", "purchase_rate", "cost_per_m"],
    "gst": ["gst", "gst_rate", "gst%"],
    "udhaar": ["udhaar", "balance", "due", "opening_balance", "owes"],
    "we_owe": ["we_owe", "balance", "due", "opening_balance"],
}


def template_csv(kind):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(TEMPLATES[kind])
    for row in EXAMPLES[kind]:
        w.writerow(row)
    return buf.getvalue()


def _num(v, field, errors, row_no, required=False):
    v = (v or "").replace(",", "").replace("₹", "").strip()
    if not v:
        if required:
            errors.append(f"Row {row_no}: {field} is empty")
        return 0.0
    try:
        return float(v)
    except ValueError:
        errors.append(f"Row {row_no}: {field} '{v}' is not a number")
        return 0.0


def parse(kind, text):
    """Returns (rows, errors). rows are clean dicts ready to save."""
    if kind not in TEMPLATES:
        raise ValueError("unknown import type")
    text = text.lstrip("﻿")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["The file is empty"]
    header = {h.strip().lower().replace(" ", "_"): h for h in reader.fieldnames if h}

    def col(name):
        for a in ALIASES.get(name, [name]):
            if a in header:
                return header[a]
        return None

    rows, errors = [], []
    for i, raw in enumerate(reader, start=2):
        get = lambda n: (raw.get(col(n)) or "").strip() if col(n) else ""
        if not any((v or "").strip() for v in raw.values() if isinstance(v, str)):
            continue
        if kind == "bundles":
            use = get("use").lower()
            use = {"pant": "pant", "pants": "pant", "trouser": "pant", "shirting": "shirt", "suiting": "pant",
                   "kurti": "kurta", "lady": "ladies", "ladies": "ladies", "women": "ladies"}.get(use, use)
            if use not in ("shirt", "pant", "kurta", "ladies"):
                use = "other"
            q = get("quality").lower()
            r = {
                "code": get("code").upper(), "purpose": use, "fabric": get("cloth"), "color": get("color"),
                "pattern": get("pattern"), "grade": "premium" if q in ("premium", "p", "yes", "1", "high") else "regular",
                "width": get("width"), "length_m": _num(get("meters"), "meters", errors, i, required=True),
                "price_per_m": _num(get("sell_rate"), "sell_rate", errors, i), "cost_per_m": _num(get("cost_rate"), "cost_rate", errors, i),
                "hsn": get("hsn"), "gst_rate": _num(get("gst"), "gst", errors, i) if get("gst") else None,
                "supplier": get("supplier"), "notes": get("notes"), "_row": i,
            }
            if r["length_m"] <= 0 and f"Row {i}: meters is empty" not in errors:
                errors.append(f"Row {i}: meters must be more than 0")
        else:
            name = get("name")
            if not name:
                errors.append(f"Row {i}: name is empty")
            bal_field = "udhaar" if kind == "customers" else "we_owe"
            r = {"name": name, "phone": get("phone"), "gstin": get("gstin").upper(), "state_code": get("state_code").zfill(2) if get("state_code") else "",
                 "address": get("address"), "opening_balance": _num(get(bal_field), bal_field, errors, i), "_row": i}
        rows.append(r)
    return rows, errors
