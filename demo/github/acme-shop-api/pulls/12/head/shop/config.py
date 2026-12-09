"""Runtime configuration (values come from the environment)."""

import os

DATABASE_PATH = os.environ.get("SHOP_DB", "shop.db")
REQUEST_TIMEOUT_S = 5
REPORTS_DIR = os.environ.get("SHOP_REPORTS_DIR", "/var/lib/shop/reports")
