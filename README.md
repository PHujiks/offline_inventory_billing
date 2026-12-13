# Cloth Shop: offline stock, billing and udhaar

A program for a cloth raw-material shop. It replaces the paper notepad for stock, sales, GST bills, returns, purchases, expenses, and customer and supplier balances.

It runs **without internet**. One Windows PC in the shop holds all the data. Staff phones (Android or iPhone) open it in the browser over the shop's own Wi-Fi and **scan the QR sticker on a thaan with the phone camera** to sell from it. Nothing is installed from an app store, and no data leaves the shop.

```
  [ Shop PC: ClothShop.exe + data file + daily backups ]
              |
      [ Wi-Fi router, no internet needed ]
         /         |          \
   [phone]     [phone]     [iPhone]   <- https://192.168.x.x:8443, camera scans stickers
```

## Selling with the camera

1. Tap the round **Scan** button (or **New Sale → Scan thaan sticker**).
2. Point the phone at the QR sticker on the bundle cover. The phone beeps and shows the cloth: code, use, cloth, colour, pattern, quality, meters left and rate.
3. Tap a meter amount (1, 1.5, 2.5 … or **Whole**), then **Add to bill** or **Add & scan next**.
4. Pick payment (cash, UPI, card, bank or udhaar) and **Save bill**. Stock drops by itself. Print an A4 bill, a small 80 mm receipt, or send on WhatsApp.

### Why QR stickers and not handwritten codes

Reading handwriting with the camera is not reliable enough for billing: different people's handwriting, smudged markers and cloth covers lead to wrong reads, and a wrong read means the wrong bundle loses stock. So:

- **Handwritten codes keep working.** Type them in the box under the scan button (`k 12`, `K-0012` and `k0012` all match).
- **Switching to stickers needs no re-entry.** Every bundle already has its code in the app. **More → Print QR stickers** prints a sticker for every bundle that doesn't have one yet, sorted by code, with the same code printed big next to the QR. Stick each sticker on the bundle with the matching handwritten code.
- Stickers print on standard **A4 sticker sheets** (63.5 × 38.1 mm, 21 per page, from any stationery shop) or on a **label printer** (50 × 30 mm). They also carry a normal barcode, so a USB barcode scanner on the PC works too.

### Why the phone needs the shop certificate once

Phone browsers only turn on the camera for secure (`https`) pages. The shop PC creates its own private certificate the first time it runs. Each phone installs it once (**More → Connect phones** shows a QR code and the steps for Android and iPhone). After that the phone opens the secure address without warnings. If the PC's Wi-Fi address changes, phones keep working without doing this again.

A phone can also skip the certificate: the browser shows a warning, tap **Advanced → Proceed**, and the camera works, but the warning comes back from time to time.

## Everything else it does

- **Day one setup:** a "Getting started" list on the home screen. **Import from Excel** brings in existing bundles (with their handwritten codes), customers with old udhaar, and suppliers with old dues. Download the template, fill it, save as CSV, check the preview, and save.
- **Stock:** filter by use (shirt, pant, kurta, ladies), quality, colour, pattern, small leftover pieces, or search words like `blue check`. Each bundle shows its full history.
- **Purchases:** the supplier's bill with its bundles; the app gives new codes and prints their stickers. Supplier payments and dues.
- **Returns:** a customer return makes a GST credit note and puts the cloth back in the same bundle. The money first reduces their udhaar, and the rest is refunded. **Return to supplier** reduces stock and what the shop owes.
- **Fixing mistakes:** edit or cancel a bill (with a reason), cancel a purchase entered by mistake, correct a bundle's meters (owner, with a reason), delete a wrong payment (owner). Staff can only change their own bills from the same day.
- **Activity log:** every change by anyone, with who and when. It can't be deleted.
- **Udhaar:** each customer's account, payments, and a WhatsApp reminder.
- **Expenses and cash:** tea, salary, rent, transport and so on. The day summary shows cash in, cash out and cash in hand to match with the drawer.
- **GST:** tax invoices with running numbers per financial year, CGST/SGST or IGST by state, credit notes, and B2B/B2C/HSN/credit note/purchase registers as Excel files for the CA.
- **Staff logins with PIN**, and owner-only settings.
- **Hindi or English** with one tap.
- **Backups:** automatic every day and at every start, plus a pen drive folder if set. Restore from **More → Backup & restore**; a safety copy is made before restoring.
- **Start with Windows:** a switch in Shop settings.

## Setting up the shop

1. **PC:** any Windows 10 or 11 PC or laptop. From the repository's **Actions** tab open the latest successful "Build Windows program" run and download **ClothShop-windows**. Unzip it to e.g. `C:\ClothShop` and double-click `ClothShop.exe`. If Windows Firewall asks, allow **Private networks**.
2. **Wi-Fi:** any Wi-Fi router works; it doesn't need internet. Connect the PC and the phones to it. In the router settings give the PC a fixed address (often called "DHCP reservation").
3. **First run:** the browser opens on the PC. Enter the shop name, owner name and PIN, then the GSTIN, address and state.
4. Follow the **Getting started** list on the home screen: staff, import stock and balances, connect phones, print stickers.

Keep the ClothShop window open while the shop is open (it can be minimised). Data is in `Documents\ClothShopData` on the PC.

## For developers

Python 3.10+, FastAPI, SQLite. No build step for the web pages.

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python run.py            # http://localhost:8000 and https://<ip>:8443
.venv/bin/python -m pytest -q
```

- `run.py`: starts the http and https servers, backups, firewall rule
- `shopapp/main.py`: the API
- `shopapp/db.py`: SQLite schema, migrations, backup and restore
- `shopapp/certs.py`: the shop's private certificate authority
- `shopapp/importer.py`: Excel/CSV import
- `shopapp/pages.py`: invoice, credit note, receipt and sticker pages
- `shopapp/gst.py`, `shopapp/barcode.py`: GST maths, Code 128
- `shopapp/static/`: the web app (`app.js`, Hindi text in `i18n.js`, QR reader in `vendor/jsQR.js`, Apache-2.0)
- `.github/workflows/build-windows.yml`: tests, then builds and smoke-tests `ClothShop.exe`
