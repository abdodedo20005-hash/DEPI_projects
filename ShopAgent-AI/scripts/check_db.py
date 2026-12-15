"""check_db.py: quick look at the built SQLite database. Run from anywhere: python scripts/check_db.py"""

import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # so "from shopagent import ..." works

from shopagent.config import DATA_DIR  # noqa: E402

c = sqlite3.connect(DATA_DIR / "shop.db")
print("products:", c.execute("SELECT COUNT(*) FROM products").fetchone()[0])
print("customers:", c.execute("SELECT COUNT(*) FROM customers").fetchone()[0])
print("invalid prices:", c.execute("SELECT COUNT(*) FROM products WHERE price IS NULL OR price <= 0").fetchone()[0])
for row in c.execute("SELECT name, category, price, stock, rating FROM products LIMIT 3"):
    print(row)
