"""Printable pages: tax invoice, credit note, and bundle stickers."""
import html
from datetime import datetime

import segno

from .barcode import code128_svg
from .gst import STATES, amount_in_words


def _e(x):
    return html.escape(str(x if x is not None else ""))


def _money(x):
    return f"{float(x):,.2f}"


def _fmt_date(d):
    try:
        return datetime.strptime(d, "%Y-%m-%d").strftime("%d-%m-%Y")
    except (TypeError, ValueError):
        return d or ""


A4_CSS = """
body{font-family:Arial,Helvetica,sans-serif;margin:0;padding:16px;color:#111;font-size:13px}
.wrap{max-width:760px;margin:auto;border:1px solid #333;padding:14px;position:relative}
h1{margin:0;font-size:20px} h2{text-align:center;font-size:14px;margin:6px 0 10px;letter-spacing:1px}
table{width:100%;border-collapse:collapse} th,td{border:1px solid #999;padding:5px;vertical-align:top}
th{background:#eee} .r{text-align:right} .small{font-size:11px;color:#555}
.top{display:flex;justify-content:space-between;gap:12px} .tot td{border:none;padding:2px 5px}
.grand{font-size:16px;font-weight:bold}
.stamp{position:absolute;top:40%;left:15%;font-size:56px;color:rgba(200,0,0,.35);transform:rotate(-20deg)}
"""

THERMAL_CSS = """
@page{size:80mm auto;margin:2mm}
body{font-family:Arial,Helvetica,sans-serif;margin:0 auto;padding:4px;width:72mm;color:#000;font-size:12px}
.wrap{position:relative} h1{font-size:16px;margin:0;text-align:center} h2{font-size:12px;text-align:center;margin:4px 0}
.c{text-align:center} .r{text-align:right} .small{font-size:10px}
table{width:100%;border-collapse:collapse} td,th{padding:2px 0;vertical-align:top;text-align:left}
hr{border:none;border-top:1px dashed #000;margin:4px 0} .grand{font-size:15px;font-weight:bold}
.stamp{font-size:20px;text-align:center;font-weight:bold}
"""

BUTTONS = """<div class="noprint" style="text-align:center;margin:14px">
<button onclick="window.print()" style="font-size:16px;padding:10px 18px;margin:4px">Print / Save PDF</button>
<button onclick="history.length>1?history.back():window.close()" style="font-size:16px;padding:10px 18px;margin:4px">Back</button></div>
<style>@media print{.noprint{display:none} body{padding:0} .wrap{border:none}}</style>"""


def _doc(title, css, body):
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{_e(title)}</title><style>{css}</style></head><body>{body}{BUTTONS}</body></html>')


def render_invoice(sale, s, size="a4", note=None):
    """note: a credit note dict (same shape as a sale) to render instead of the bill."""
    doc = note or sale
    is_note = note is not None
    number = doc["note_no"] if is_note else doc["invoice_no"]
    doc_date = doc["return_date"] if is_note else doc["sale_date"]
    state = sale["customer_state"] or s["shop_state_code"]
    title = ("CREDIT NOTE" if is_note else ("TAX INVOICE" if s.get("shop_gstin") else "BILL"))
    stamp = ""
    if not is_note and sale["cancelled"]:
        stamp = "CANCELLED"
    due = 0 if is_note else sale["total"] - sale["paid"] - sale.get("returned", 0)

    if size == "80":
        lines = "".join(
            f"<tr><td colspan=3>{_e(it['description'])} <span class=small>({_e(it['code'])})</span></td></tr>"
            f"<tr><td>{it['meters']:g} m × {_money(it['rate'])}</td><td class=small>{it['gst_rate']:g}%</td>"
            f"<td class=r>{_money(it['taxable'])}</td></tr>"
            for it in doc["items"]
        )
        tax = (f"<tr><td>IGST</td><td class=r>{_money(doc['igst'])}</td></tr>" if sale["interstate"] else
               f"<tr><td>CGST</td><td class=r>{_money(doc['cgst'])}</td></tr><tr><td>SGST</td><td class=r>{_money(doc['sgst'])}</td></tr>")
        body = f"""<div class="wrap"><h1>{_e(s['shop_name'])}</h1>
<div class="c small">{_e(s['shop_address'])}<br>{('Ph ' + _e(s['shop_phone'])) if s['shop_phone'] else ''}
{('<br>GSTIN ' + _e(s['shop_gstin'])) if s['shop_gstin'] else ''}</div>
<h2>{title}</h2>{f'<div class=stamp>{stamp}</div>' if stamp else ''}
<div class=small>No: {_e(number)}<br>Date: {_fmt_date(doc_date)}<br>To: {_e(sale['customer_name'])}
{('<br>GSTIN ' + _e(sale['customer_gstin'])) if sale['customer_gstin'] else ''}
{('<br>Against bill ' + _e(sale['invoice_no'])) if is_note else ''}</div><hr>
<table>{lines}</table><hr><table>
<tr><td>Taxable</td><td class=r>{_money(doc['taxable'])}</td></tr>{tax}
{'' if is_note else f"<tr><td>Round off</td><td class=r>{_money(doc['round_off'])}</td></tr>"}
<tr class=grand><td>TOTAL</td><td class=r>₹{_money(doc['total'])}</td></tr>
{'' if is_note else f"<tr><td>Paid ({_e(sale['payment_mode'])})</td><td class=r>{_money(sale['paid'])}</td></tr>"}
{f"<tr><td><b>Balance</b></td><td class=r><b>{_money(due)}</b></td></tr>" if due > 0.009 else ''}
</table><hr><div class="c small">{_e(amount_in_words(doc['total']))}<br>Thank you</div></div>"""
        return _doc(number, THERMAL_CSS, body)

    rows = "".join(
        f"<tr><td>{i}</td><td>{_e(it['description'])}<div class='small'>{_e(it['code'])}</div></td>"
        f"<td>{_e(it['hsn'])}</td><td class='r'>{it['meters']:.2f}</td><td class='r'>{_money(it['rate'])}</td>"
        f"<td class='r'>{it['gst_rate']:g}%</td><td class='r'>{_money(it['taxable'])}</td></tr>"
        for i, it in enumerate(doc["items"], 1)
    )
    if sale["interstate"]:
        tax = f"<tr><td>IGST</td><td class='r'>{_money(doc['igst'])}</td></tr>"
    else:
        tax = (f"<tr><td>CGST</td><td class='r'>{_money(doc['cgst'])}</td></tr>"
               f"<tr><td>SGST</td><td class='r'>{_money(doc['sgst'])}</td></tr>")
    extra = ""
    if not is_note:
        if sale["discount"]:
            extra += f"<tr><td>Discount (included above)</td><td class='r'>-{_money(sale['discount'])}</td></tr>"
        extra_after = (f"<tr><td>Round off</td><td class='r'>{_money(sale['round_off'])}</td></tr>")
        paid = f"<tr><td>Paid ({_e(sale['payment_mode'])})</td><td class='r'>{_money(sale['paid'])}</td></tr>"
        if sale.get("returned"):
            paid += f"<tr><td>Returned (credit notes)</td><td class='r'>-{_money(sale['returned'])}</td></tr>"
        if due > 0.009:
            paid += f"<tr><td><b>Balance due</b></td><td class='r'><b>{_money(due)}</b></td></tr>"
    else:
        extra_after = ""
        paid = f"<tr><td>Refunded ({_e(note['refund_mode'])})</td><td class='r'>{_money(note['refunded'])}</td></tr>"
    state_name = STATES.get(state, "")
    body = f"""<div class="wrap">{f'<div class=stamp>{stamp}</div>' if stamp else ''}
<h2>{title}</h2>
<div class="top"><div><h1>{_e(s['shop_name'])}</h1><div>{_e(s['shop_address'])}</div>
<div>{('Phone: ' + _e(s['shop_phone'])) if s['shop_phone'] else ''}</div>
<div>{('GSTIN: ' + _e(s['shop_gstin'])) if s['shop_gstin'] else ''}</div></div>
<div class="r"><div><b>{'Credit note' if is_note else 'Invoice'}:</b> {_e(number)}</div><div><b>Date:</b> {_fmt_date(doc_date)}</div>
{f"<div><b>Against invoice:</b> {_e(sale['invoice_no'])} ({_fmt_date(sale['sale_date'])})</div>" if is_note else ''}
<div><b>Place of supply:</b> {_e(state_name)} {_e(state)}</div></div></div>
<p><b>{'Customer' if is_note else 'Bill to'}:</b> {_e(sale['customer_name'])}{('<br>Phone: ' + _e(sale.get('customer_phone'))) if sale.get('customer_phone') else ''}
{('<br>GSTIN: ' + _e(sale['customer_gstin'])) if sale['customer_gstin'] else ''}</p>
<table><tr><th>#</th><th>Item</th><th>HSN</th><th class="r">Meters</th><th class="r">Rate</th><th class="r">GST</th><th class="r">Taxable</th></tr>
{rows}</table>
<table class="tot" style="width:auto;margin-left:auto;margin-top:8px">
<tr><td>Taxable value</td><td class="r">{_money(doc['taxable'])}</td></tr>{extra}{tax}{extra_after}
<tr class="grand"><td>Total</td><td class="r">₹ {_money(doc['total'])}</td></tr>{paid}
</table>
<p>{_e(amount_in_words(doc['total']))}</p>
{f"<p class='small'>Reason: {_e(note['reason'])}</p>" if is_note and note.get('reason') else ''}
<p class="small">Made by {_e(doc.get('staff') or '')}. This is a computer generated document.</p></div>"""
    return _doc(number, A4_CSS, body)


def render_labels(rows, s, layout="a4"):
    cells = []
    for b in rows:
        info = " · ".join(x for x in (b["fabric"], b["color"], b["pattern"]) if x)
        qr = segno.make_qr(b["code"], error="m").svg_inline(scale=3, border=1)
        cells.append(
            f"<div class='lab'><div class='q'>{qr}</div><div class='tx'><div class='code'>{_e(b['code'])}</div>"
            f"<div class='info'><b>{_e((b['purpose'] or '').upper())}</b>{' · ★' if b['grade'] == 'premium' else ''}</div>"
            f"<div class='info'>{_e(info)}</div><div class='info'>{b['length_m']:g} m</div></div>"
            f"<div class='bar'>{code128_svg(b['code'], module=1.4, height=26)}</div></div>"
        )
    if layout == "roll":
        css = """@page{size:50mm 30mm;margin:0} body{margin:0;font-family:Arial,sans-serif}
.lab{width:50mm;height:30mm;padding:1.5mm;display:grid;grid-template-columns:19mm 1fr;grid-template-rows:1fr 6mm;gap:0 1mm;page-break-after:always;overflow:hidden}
.q svg{width:19mm;height:19mm} .code{font-size:15px;font-weight:bold} .info{font-size:8px;line-height:1.2}
.bar{grid-column:1/3} .bar svg{width:100%;height:6mm}"""
    else:
        css = """@page{size:A4;margin:10mm 7mm} body{margin:0;font-family:Arial,sans-serif}
.grid{display:grid;grid-template-columns:repeat(3,63.5mm);grid-auto-rows:38.1mm;gap:0 2.5mm}
.lab{border:1px dashed #bbb;padding:2mm;display:grid;grid-template-columns:22mm 1fr;grid-template-rows:1fr 7mm;gap:0 1.5mm;overflow:hidden;page-break-inside:avoid}
.q svg{width:22mm;height:22mm} .code{font-size:18px;font-weight:bold} .info{font-size:9px;line-height:1.25}
.bar{grid-column:1/3} .bar svg{width:100%;height:7mm}
@media print{.lab{border-color:transparent}}"""
    ids = ",".join(str(b["id"]) for b in rows)
    top = f"""<div class="noprint" style="padding:10px;font-family:Arial">
<b>{_e(s['shop_name'])}</b> · {len(rows)} stickers ·
<a href="?ids={ids}&layout=a4">A4 sheet (21 per page)</a> · <a href="?ids={ids}&layout=roll">Label printer roll (50×30 mm)</a><br><br>
<button onclick="window.print()" style="font-size:16px;padding:8px 14px">Print stickers</button>
<button id="mk" style="font-size:16px;padding:8px 14px">Mark these as stuck on</button> <span id="msg"></span></div>
<script>document.getElementById('mk').onclick=async()=>{{const r=await fetch('/api/bundles/mark-printed',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{ids:[{ids}]}})}});document.getElementById('msg').textContent=r.ok?'Done':'Failed';}};</script>
<style>@media print{{.noprint{{display:none}}}}</style>"""
    return (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Stickers</title><style>{css}</style></head><body>{top}<div class="grid">{"".join(cells) or "No bundles selected."}</div></body></html>')
