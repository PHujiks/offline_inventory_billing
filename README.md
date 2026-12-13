# Cloth Shop: offline stock, billing and udhaar

A small program for a cloth raw-material shop. It replaces the paper notepad for stock, sales, GST bills, purchases, and customer and supplier balances.

It runs **without internet**. One Windows PC in the shop holds all the data. Staff phones (Android or iPhone) open it in the browser over the shop's own Wi-Fi. Nothing is installed on the phones, and no data leaves the shop.

```
  [ Shop PC: ClothShop.exe + data file ]
              |
      [ Wi-Fi router, not connected to the internet ]
         /         |          \
   [phone]     [phone]     [iPhone]   <- open http://192.168.x.x:8000 in the browser
```

## What it does

- **Bundle codes:** every bundle (thaan) gets a short code like `S-0012` (S = shirt, P = pant, K = kurta, L = ladies, X = other). Write it on the cover by hand for now. Later, print the same code as a barcode sticker from the app; a cheap USB barcode scanner on the PC types the code exactly as if typed by hand, so nothing changes.
- **Stock search:** filter by use (shirt, pant, kurta, ladies), quality (premium or regular), color and pattern, or type words like `blue check`. Shows meters left in each bundle.
- **New purchase:** pick the supplier, add each bundle with its length and rates, and the app gives each bundle its code. Records what was paid now; the rest goes into the supplier's account.
- **Existing stock:** "Add existing bundle" for bundles already in the shop on day one, with any code you already wrote on them.
- **Sale:** type the bundle code, enter meters (or tick "whole bundle"), and save. Stock drops automatically. GST is worked out as CGST + SGST, or IGST when the customer's GSTIN is from another state.
- **Bill:** a proper tax invoice with GSTIN, HSN, amount in words and a running bill number per financial year (`INV2627-0001`). Print it, or "Save as PDF" on the phone and send it on WhatsApp.
- **Udhaar:** a sale can be fully or partly on credit for a saved customer. Each customer has an account page, payments received, and a WhatsApp reminder button.
- **Suppliers:** the same account view for what the shop owes each supplier.
- **Reports:** today's sales, meters sold, cash/UPI split, udhaar given and collected. A GST summary (B2B, B2C, HSN-wise) with CSV downloads for the CA or GSTR-1.
- **Staff logins:** each person logs in with their name and a PIN, and every bill shows who made it. Only the owner can change settings, cancel bills or correct stock.
- **Hindi or English:** switch with the button at the top right.
- **Backups:** a copy of the data is saved every day, and on every start. Set a pen drive folder in Settings for a second copy.

## Setting up the shop

1. **PC:** any Windows 10 or 11 PC or laptop. Download `ClothShop-windows` from the latest successful run under the repository's **Actions** tab, unzip it to e.g. `C:\ClothShop`, and double-click `ClothShop.exe`. When Windows Firewall asks, allow **Private networks**.
2. **Wi-Fi:** use any Wi-Fi router without an internet connection (or switch off its internet). Connect the PC and the phones to it. Tip: give the PC a fixed IP address in the router settings so the address on phones never changes.
3. **First run:** the browser opens on the PC. Enter the shop name, owner name and a PIN. Then fill in the shop's GSTIN, address and state in Settings.
4. **Phones:** open **More → Connect phones** on the PC and scan the QR code with each phone's camera. In the phone browser menu choose **Add to Home screen**.
5. **Staff:** add each person under **More → Staff logins**.
6. **Day one stock:** add the bundles already in the shop with **Stock → Add existing bundle**.

Keep the black window of ClothShop.exe open while the shop is open. Data is kept in `Documents\ClothShopData` on the PC.

## For developers

Python 3.10+, FastAPI and SQLite. No build step for the web pages.

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt pytest httpx
.venv/bin/python run.py            # http://localhost:8000
.venv/bin/python -m pytest -q
```

- `shopapp/main.py`: API, invoice and label pages
- `shopapp/db.py`: SQLite schema and backups
- `shopapp/gst.py`: GST maths, amount in words, state codes
- `shopapp/barcode.py`: Code 128 barcode SVG
- `shopapp/static/`: the phone/PC web app (`app.js`, Hindi text in `i18n.js`)
- `.github/workflows/build-windows.yml`: runs tests and builds `ClothShop.exe` with PyInstaller
