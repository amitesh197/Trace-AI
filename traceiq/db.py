"""Data access for TraceIQ.

The pipeline tables are Parquet files (data/parquet): call plan tables are split into one
file per team, with rows sorted by territory then jnj_id, so Parquet's per-block min/max
statistics act as a territory index; jnj_territory_index maps a jnj_id to every territory it
appears in. DuckDB queries the files in place through views under the `jib_aws` schema,
reading only the blocks a query needs. With TRACEIQ_DATA_SOURCE=s3 the files are copied once
from the S3 bucket (filled by scripts/load_athena.py) to a local cache at startup.

The rest of the code only calls `query()`.
"""
import contextvars
import os
import threading
from functools import lru_cache

import duckdb
import pandas as pd
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))
DATA_DIR = os.environ.get("TRACEIQ_DATA_DIR", os.path.join(ROOT, "data", "parquet"))
SOURCE = os.environ.get("TRACEIQ_DATA_SOURCE", "local").strip().lower()   # "local" or "s3"
BUCKET = os.environ.get("TRACEIQ_S3_BUCKET", "").strip()
S3_PREFIX = "jib_aws"
CACHE_DIR = os.path.join(ROOT, ".cache", "s3", "parquet")

CALL_PLAN_TABLES = [
    "lnd_iconnect_call_plan_hcp", "lnd_iconnect_call_plan_account", "stg_iconnect_call_plan_hcp",
    "stg_iconnect_call_plan_account", "inp_cppa_srchb_univ", "pre_proc_cppa_srchb_univ", "proc_cppa_srchb_univ",
    "post_proc_cppa_srchb_univ", "mstr_cppa_srchb_univ", "iconnect_cp_out", "iconnect_final_call_plan_out",
]
REFERENCE_TABLES = [
    "team_type", "mstr_cust_terr_zip", "lnd_ce_forced_ins", "lnd_ce_forced_del", "spec_incl_excl", "jnj_affiliation",
    "itci_jnj_exclusion", "mstr_jcpm_employee_veeva", "caplyta_hcp_tier", "onc_vsap_q326", "imm_derm_mapping",
    "under_capacity_terr",
]
EXTRA_TABLES = ["jnj_territory_index", "hcp_master", "hcp_engagement", "jcpm_rep_roster", "jcpm_daily_activity"]
TABLES = CALL_PLAN_TABLES + REFERENCE_TABLES   # the pipeline tables from the process document
ALL_TABLES = TABLES + EXTRA_TABLES
CURRENT_QUARTER = "Q3'26"
HISTORY = {"Q1'26": "q1_26", "Q2'26": "q2_26"}   # earlier quarters: schema q1_26 / q2_26, same table names


def schema(quarter: str) -> str:
    """The SQL schema holding a quarter's tables (jib_aws is the current quarter)."""
    return HISTORY.get(quarter, "jib_aws")


def quarters() -> list[str]:
    return [q for q in HISTORY if os.path.isdir(os.path.join(DATA_DIR, "history", q.replace("'", "_")))] + [CURRENT_QUARTER]
_lock = threading.Lock()
_reads = contextvars.ContextVar("traceiq_reads", default=None)   # rows read, for the live progress bar


def start_read_count():
    c = {"queries": 0, "rows": 0}
    _reads.set(c)
    return c


def read_count() -> dict:
    return dict(_reads.get() or {"queries": 0, "rows": 0})


def _counted(n: int):
    c = _reads.get()
    if c is not None:
        c["queries"] += 1
        c["rows"] += n


def _download_from_s3() -> str:
    import boto3
    if not BUCKET:
        raise RuntimeError("TRACEIQ_DATA_SOURCE=s3 needs TRACEIQ_S3_BUCKET in .env")
    s3 = boto3.client("s3", region_name=os.environ.get("AWS_REGION", "us-east-1"))
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix="history/"):
        for obj in page.get("Contents", []):
            if obj["Key"].endswith(".parquet"):
                dest = os.path.join(CACHE_DIR, *obj["Key"].split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if not os.path.exists(dest) or os.path.getsize(dest) != obj["Size"]:
                    s3.download_file(BUCKET, obj["Key"], dest)
    for page in paginator.paginate(Bucket=BUCKET, Prefix=f"{S3_PREFIX}/"):
        for obj in page.get("Contents", []):
            rel = obj["Key"][len(S3_PREFIX) + 1:]
            if not rel.endswith(".parquet"):
                continue
            # s3 layout: jib_aws/<table>/<file>.parquet ; local: <table>/<file>.parquet or <table>.parquet
            table, fname = rel.split("/", 1)
            dest = os.path.join(CACHE_DIR, table, fname) if table in CALL_PLAN_TABLES else os.path.join(CACHE_DIR, f"{table}.parquet")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if not os.path.exists(dest) or os.path.getsize(dest) != obj["Size"]:
                s3.download_file(BUCKET, obj["Key"], dest)
    return CACHE_DIR


def source_description() -> str:
    return f"S3 bucket {BUCKET} (Parquet)" if SOURCE == "s3" else "local Parquet files (data/parquet)"


def data_folder() -> str:
    return _download_from_s3() if SOURCE == "s3" else DATA_DIR


@lru_cache(maxsize=1)
def connection() -> duckdb.DuckDBPyConnection:
    folder = data_folder()
    con = duckdb.connect(":memory:")
    con.execute("SET parquet_metadata_cache = true")
    con.execute("CREATE SCHEMA IF NOT EXISTS jib_aws")
    for t in ALL_TABLES:
        if t in CALL_PLAN_TABLES:
            path = os.path.join(folder, t, "*.parquet")
        else:
            path = os.path.join(folder, f"{t}.parquet")
        path = path.replace("\\", "/").replace("'", "''")
        con.execute(f"CREATE VIEW jib_aws.{t} AS SELECT * FROM read_parquet('{path}')")
    for q, sch in HISTORY.items():           # earlier quarters, where present
        hdir = os.path.join(folder, "history", q.replace("'", "_"))
        if not os.path.isdir(hdir):
            continue
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {sch}")
        for t in TABLES:
            p = os.path.join(hdir, t, "*.parquet") if t in CALL_PLAN_TABLES else os.path.join(hdir, f"{t}.parquet")
            if os.path.exists(p) or t in CALL_PLAN_TABLES:
                p = p.replace("\\", "/").replace("'", "''")
                con.execute(f"CREATE VIEW {sch}.{t} AS SELECT * FROM read_parquet('{p}')")
    return con


def query(sql: str, params: list | None = None) -> list[dict]:
    """Run a query and return rows as dicts. Always use parameters for user input."""
    with _lock:
        cur = connection().cursor()
    cur.execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, row)) for row in cur.fetchall()]
    _counted(len(rows))
    return rows


def df(sql: str, params: list | None = None) -> pd.DataFrame:
    with _lock:
        cur = connection().cursor()
    out = cur.execute(sql, params or []).df()
    _counted(len(out))
    return out


def frame(table: str, where: str = "", params: list | None = None) -> pd.DataFrame:
    """Rows of a table as a DataFrame of strings, optionally filtered (e.g. one customer)."""
    sql = f"SELECT * FROM jib_aws.{table}" + (f" WHERE {where}" if where else "")
    out = df(sql, params)
    return out.astype(str).replace({"None": "", "nan": "", "<NA>": ""})


def territories_of(jnj_id: str) -> list[str]:
    return [r["territory"] for r in query("SELECT DISTINCT territory FROM jib_aws.jnj_territory_index WHERE jnj_id = ?", [jnj_id])]
