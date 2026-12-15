"""check.py: quick look at the raw Kaggle CSV. Run from anywhere: python scripts/check.py"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # so "from shopagent import ..." works

import pandas as pd  # noqa: E402

from shopagent.config import DATA_DIR  # noqa: E402

df = pd.read_csv(DATA_DIR / "amazon.csv")
print(df.columns.tolist())
print(len(df))
print(df.head(3))
