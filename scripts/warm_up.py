"""Prepare everything the websites need, so the first page loads fast (safe to run again).

  python scripts/warm_up.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from traceiq import recommender, summary  # noqa: E402

t = time.time()
summary.change_events(); summary.funnel_counts()
print(f"Dashboard numbers ready ({time.time() - t:.0f}s)")
t = time.time()
m = recommender.model_info()
print(f"Recommender ready, AUC {m['auc']} ({time.time() - t:.0f}s)")
