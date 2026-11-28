"""Test setup: offline mode, built-in hash embeddings (no downloads), and a throwaway state folder."""
import os
import sys
import tempfile

STATE = tempfile.mkdtemp(prefix="traceiq_test_")
os.environ.update(TRACEIQ_MODE="offline", TRACEIQ_EMBEDDINGS="hash", TRACEIQ_STATE_DIR=STATE, TRACEIQ_MEMORY="local",
                  TRACEIQ_DATA_SOURCE="local", LANGSMITH_TRACING="false", TRACEIQ_LLM_CACHE="true",
                  TRACEIQ_LLM_RPM="1000")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

_built = {"kb": False}


@pytest.fixture(scope="session")
def cases():
    return pd.read_csv(os.path.join(ROOT, "evals", "answer_key", "test_cases.csv"), dtype=str, keep_default_na=False).set_index("case_id")


@pytest.fixture(scope="session")
def kb():
    if not _built["kb"]:
        import runpy
        runpy.run_path(os.path.join(ROOT, "scripts", "build_knowledge_base.py"), run_name="__main__")
        _built["kb"] = True
    return True
