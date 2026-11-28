"""Train (or retrain) the next-best-HCP model and score this quarter's HCPs.

  python scripts/train_recommender.py

Learns from the Q2'26 engagement history which HCPs went on to productive engagement, then
scores Q3'26 HCPs for next quarter's planning. Saved under TRACEIQ_STATE_DIR/models.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from traceiq import recommender  # noqa: E402

meta = recommender.train()
print(f"Model trained on {meta['trained_rows']:,} rows; AUC on held-out history: {meta['auc']}")
print("Strongest signals:", ", ".join(f"{k} ({v})" for k, v in meta["feature_importance"][:4]))
