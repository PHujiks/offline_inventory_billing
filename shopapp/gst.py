"""GST maths and helpers for bills."""
import re


def r2(x: float) -> float:
    return round(float(x) + 1e-9, 2)


def norm_code(code: str) -> str:
    """'k-0123', 'K 0123', 'K0123' all match the same bundle."""
    return re.sub(r"[^A-Z0-9]", "", (code or "").upper())


def compute_bill(items, interstate: bool, prices_include_gst: bool, discount: float = 0.0):
    """items: list of dicts with meters, rate, gst_rate. Returns per-line and total figures.

    Discount is a bill-level amount taken off the taxable value, spread across lines
    in proportion to their value so each line's tax stays correct.
    """
    lines = []
    gross = 0.0
    for it in items:
        amt = float(it["meters"]) * float(it["rate"])
        if prices_include_gst:
            amt = amt / (1 + float(it["gst_rate"]) / 100)
        lines.append({**it, "_gross": amt})
        gross += amt
    discount = max(0.0, float(discount or 0))
    if discount > gross:
        discount = gross
    taxable_total = cgst = sgst = igst = 0.0
    for ln in lines:
        share = (ln["_gross"] / gross * discount) if gross else 0.0
        taxable = r2(ln["_gross"] - share)
        rate = float(ln["gst_rate"])
        if interstate:
            tax = r2(taxable * rate / 100)
            igst += tax
        else:
            half = r2(taxable * rate / 200)
            tax = half * 2
            cgst += half
            sgst += half
        ln["taxable"] = taxable
        ln["tax"] = r2(tax)
        del ln["_gross"]
        taxable_total += taxable
    exact = taxable_total + cgst + sgst + igst
    total = float(round(exact))
    return {
        "lines": lines,
        "taxable": r2(taxable_total),
        "cgst": r2(cgst),
        "sgst": r2(sgst),
        "igst": r2(igst),
        "discount": r2(discount),
        "round_off": r2(total - exact),
        "total": r2(total),
    }


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
         "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
         "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n):
    if n < 20:
        return _ONES[n]
    return (_TENS[n // 10] + " " + _ONES[n % 10]).strip()


def _three(n):
    h, rest = divmod(n, 100)
    parts = []
    if h:
        parts.append(_ONES[h] + " Hundred")
    if rest:
        parts.append(_two(rest))
    return " ".join(parts)


def amount_in_words(amount: float) -> str:
    """Indian numbering: 1,25,430 -> One Lakh Twenty Five Thousand Four Hundred Thirty."""
    rupees = int(round(amount))
    if rupees == 0:
        return "Rupees Zero Only"
    parts = []
    crore, rupees = divmod(rupees, 10_000_000)
    lakh, rupees = divmod(rupees, 100_000)
    thousand, rupees = divmod(rupees, 1000)
    if crore:
        parts.append(_three(crore) if crore < 1000 else str(crore))
        parts.append("Crore")
    if lakh:
        parts += [_two(lakh), "Lakh"]
    if thousand:
        parts += [_two(thousand), "Thousand"]
    if rupees:
        parts.append(_three(rupees))
    return "Rupees " + " ".join(p for p in parts if p) + " Only"


STATES = {
    "01": "Jammu & Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh",
    "24": "Gujarat", "26": "Dadra & Nagar Haveli and Daman & Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman & Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh",
}
