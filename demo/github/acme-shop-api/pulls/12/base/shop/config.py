"""Runtime configuration (values come from the environment)."""

import os

DATABASE_PATH = os.environ.get("SHOP_DB", "shop.db")
REQUEST_TIMEOUT_S = 5
