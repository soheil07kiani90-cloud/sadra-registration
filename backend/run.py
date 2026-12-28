"""اجرای بک‌اند: سرور + معرفی خودکار در شبکه‌ی محلی (mDNS و UDP).

    python run.py
"""

from __future__ import annotations

import logging
import sys

import uvicorn

import config
from app import app
from discovery import DiscoveryService


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    discovery = DiscoveryService(config.PORT)
    ips = discovery.start()

    print("=" * 68)
    print(f"  {config.SCHOOL_NAME} — سرویس پیش‌ثبت‌نام (بک‌اند پایتون)")
    print(f"  Local:          http://127.0.0.1:{config.PORT}")
    for ip in ips:
        print(f"  Network (LAN):  http://{ip}:{config.PORT}")
    print(f"  mDNS:           {config.MDNS_HOSTNAME}.local:{config.PORT}  ({config.MDNS_SERVICE_TYPE})")
    print(f"  UDP discovery:  UDP {config.UDP_DISCOVERY_PORT}  (پیام: {config.UDP_DISCOVERY_MAGIC})")
    print(f"  API docs:       http://127.0.0.1:{config.PORT}/docs")
    if config.ADMIN_PASSWORD == "sadra-admin":
        print("  ADMIN:          رمز پیش‌فرض sadra-admin است؛ برای استفاده واقعی ADMIN_PASSWORD را عوض کن.")
    print("=" * 68, flush=True)

    try:
        uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="info")
    finally:
        discovery.stop()


if __name__ == "__main__":
    main()
