"""Start the shop server on this PC. Phones on the same Wi-Fi open the address it prints."""
import argparse
import glob
import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from shopapp.main import create_app, lan_ips


def default_data_dir() -> str:
    return str(Path.home() / "Documents" / "ClothShopData")


def backup_loop(app, keep=60):
    """Back up once at start and then every 24 hours. Keeps the newest `keep` copies per folder."""
    while True:
        db = app.state.db
        dirs = {app.state.backup_dir}
        extra = db.settings().get("backup_dir")
        if extra:
            dirs.add(extra)
        for d in dirs:
            try:
                db.backup(d)
                files = sorted(glob.glob(os.path.join(d, "shop-backup-*.db")))
                for old in files[:-keep]:
                    os.remove(old)
            except OSError as e:
                print(f"Backup to {d} failed: {e}")
        time.sleep(24 * 3600)


def main():
    ap = argparse.ArgumentParser(description="Cloth shop offline billing")
    ap.add_argument("--data", default=os.environ.get("SHOP_DATA", default_data_dir()))
    ap.add_argument("--port", type=int, default=int(os.environ.get("SHOP_PORT", "8000")))
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.data, exist_ok=True)
    app = create_app(os.path.join(args.data, "shop.db"), os.path.join(args.data, "backups"))
    threading.Thread(target=backup_loop, args=(app,), daemon=True).start()

    print("=" * 60)
    print(" Cloth Shop is running. Keep this window open.")
    print(f" Data folder: {args.data}")
    print(" On this PC open:   http://localhost:%d" % args.port)
    for ip in lan_ips():
        print(f" On phones open:    http://{ip}:{args.port}")
    print("=" * 60)
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{args.port}")).start()
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")


if __name__ == "__main__":
    sys.exit(main())
