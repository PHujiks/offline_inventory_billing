"""Start the shop server on this PC. Phones on the same Wi-Fi open the address it prints.

Two addresses are served:
  http://<pc>:8000   for this PC (and for phones to download the shop certificate)
  https://<pc>:8443  for phones, so the camera can scan bundle stickers
"""
import argparse
import asyncio
import glob
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from shopapp.certs import ensure_server_cert
from shopapp.main import create_app, lan_ips


def default_data_dir() -> str:
    return str(Path.home() / "Documents" / "ClothShopData")


def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return f'"{sys.executable}" "{os.path.abspath(__file__)}"'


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
                for old in sorted(glob.glob(os.path.join(d, "shop-backup-*.db")))[:-keep]:
                    os.remove(old)
            except OSError as e:
                print(f"Backup to {d} failed: {e}")
        time.sleep(24 * 3600)


def allow_through_windows_firewall(ports):
    """Best effort: the first run asks Windows to allow the two ports on private networks."""
    if sys.platform != "win32":
        return
    for p in ports:
        subprocess.run(["netsh", "advfirewall", "firewall", "add", "rule", f"name=Cloth Shop {p}", "dir=in",
                        "action=allow", "protocol=TCP", f"localport={p}", "profile=private"],
                       capture_output=True, check=False)


async def serve(app, http_port, https_port, certfile, keyfile):
    servers = [uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=http_port, log_level="warning"))]
    if https_port:
        servers.append(uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=https_port, log_level="warning",
                                                     ssl_certfile=certfile, ssl_keyfile=keyfile)))
    await asyncio.gather(*(s.serve() for s in servers))


def main():
    ap = argparse.ArgumentParser(description="Cloth shop offline billing")
    ap.add_argument("--data", default=os.environ.get("SHOP_DATA", default_data_dir()))
    ap.add_argument("--port", type=int, default=int(os.environ.get("SHOP_PORT", "8000")))
    ap.add_argument("--https-port", type=int, default=int(os.environ.get("SHOP_HTTPS_PORT", "8443")),
                    help="0 turns the secure address off")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    os.makedirs(args.data, exist_ok=True)
    cert_dir = os.path.join(args.data, "certs")
    ips = lan_ips()
    certfile = keyfile = None
    if args.https_port:
        certfile, keyfile = ensure_server_cert(cert_dir, ips)

    app = create_app(os.path.join(args.data, "shop.db"), os.path.join(args.data, "backups"),
                     cert_dir=cert_dir if args.https_port else None)
    app.state.http_port = args.port
    app.state.https_port = args.https_port or None
    app.state.launch_cmd = launch_command()
    threading.Thread(target=backup_loop, args=(app,), daemon=True).start()
    allow_through_windows_firewall([p for p in (args.port, args.https_port) if p])

    print("=" * 64)
    print(" Cloth Shop is running. Keep this window open (you can minimise it).")
    print(f" Data folder: {args.data}")
    print(f" On this PC open:  http://localhost:{args.port}")
    for ip in ips:
        if args.https_port:
            print(f" On phones open:   https://{ip}:{args.https_port}")
    print(" To connect a phone: on this PC open More > Connect phones.")
    print("=" * 64)
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{args.port}")).start()
    asyncio.run(serve(app, args.port, args.https_port, certfile, keyfile))


if __name__ == "__main__":
    sys.exit(main())
