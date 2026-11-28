"""Upload the Parquet tables to S3 and create matching Athena tables.

  python scripts/load_athena.py --bucket my-traceiq-bucket

Layout in S3: s3://<bucket>/jib_aws/<table>/<file>.parquet (call plan tables keep one file per
team, sorted by territory); earlier quarters under s3://<bucket>/history/<Q1_26|Q2_26>/<table>/. Creates the Glue database `jib_aws` and one external Parquet table
per folder. Query results go to s3://<bucket>/athena-results/.
"""
import argparse
import os
import sys
import time

import boto3
import pyarrow.parquet as pq
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))
from traceiq.db import ALL_TABLES, CALL_PLAN_TABLES, DATA_DIR, S3_PREFIX  # noqa: E402

TYPES = {"string": "string", "large_string": "string", "int64": "bigint", "int32": "int", "double": "double",
         "float": "float", "bool": "boolean"}


def run(athena, sql, out):
    qid = athena.start_query_execution(QueryString=sql, ResultConfiguration={"OutputLocation": out})["QueryExecutionId"]
    while True:
        st = athena.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
        if st["State"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            if st["State"] != "SUCCEEDED":
                raise RuntimeError(f"{st['State']}: {st.get('StateChangeReason')}\n{sql}")
            return qid
        time.sleep(1)


def files_of(t):
    if t in CALL_PLAN_TABLES:
        folder = os.path.join(DATA_DIR, t)
        return [os.path.join(folder, f) for f in sorted(os.listdir(folder)) if f.endswith(".parquet")]
    return [os.path.join(DATA_DIR, f"{t}.parquet")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket", default=os.environ.get("TRACEIQ_S3_BUCKET"), required=not os.environ.get("TRACEIQ_S3_BUCKET"))
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    ap.add_argument("--skip-athena", action="store_true", help="only upload the files")
    a = ap.parse_args()
    s3 = boto3.client("s3", region_name=a.region)
    athena = boto3.client("athena", region_name=a.region)
    out = f"s3://{a.bucket}/athena-results/"
    if not a.skip_athena:
        run(athena, "CREATE DATABASE IF NOT EXISTS jib_aws", out)
    for t in ALL_TABLES:
        files = files_of(t)
        for p in files:
            s3.upload_file(p, a.bucket, f"{S3_PREFIX}/{t}/{os.path.basename(p)}")
        if a.skip_athena:
            print(f"uploaded {t} ({len(files)} file(s))")
            continue
        schema = pq.read_schema(files[0])
        cols = ",\n  ".join(f"`{f.name}` {TYPES.get(str(f.type), 'string')}" for f in schema)
        run(athena, f"DROP TABLE IF EXISTS jib_aws.{t}", out)
        run(athena, f"CREATE EXTERNAL TABLE jib_aws.{t} (\n  {cols}\n) STORED AS PARQUET LOCATION 's3://{a.bucket}/{S3_PREFIX}/{t}/'", out)
        print(f"loaded jib_aws.{t} ({len(files)} file(s))")
    # earlier quarters: s3://<bucket>/history/<Q1_26|Q2_26>/<table>/..., Athena databases q1_26 and q2_26
    hist = os.path.join(DATA_DIR, "history")
    for q in sorted(os.listdir(hist)) if os.path.isdir(hist) else []:
        db_name = q.lower()
        if not a.skip_athena:
            run(athena, f"CREATE DATABASE IF NOT EXISTS {db_name}", out)
        for entry in sorted(os.listdir(os.path.join(hist, q))):
            p = os.path.join(hist, q, entry)
            files = [os.path.join(p, f) for f in sorted(os.listdir(p))] if os.path.isdir(p) else [p]
            table = entry.replace(".parquet", "")
            for f in files:
                s3.upload_file(f, a.bucket, f"history/{q}/{table}/{os.path.basename(f)}")
            if not a.skip_athena:
                schema = pq.read_schema(files[0])
                cols = ",\n  ".join(f"`{x.name}` {TYPES.get(str(x.type), 'string')}" for x in schema)
                run(athena, f"DROP TABLE IF EXISTS {db_name}.{table}", out)
                run(athena, f"CREATE EXTERNAL TABLE {db_name}.{table} (\n  {cols}\n) STORED AS PARQUET LOCATION 's3://{a.bucket}/history/{q}/{table}/'", out)
        print(f"loaded history {q}")
    print("Done. Try in the Athena console: SELECT COUNT(*) FROM jib_aws.iconnect_final_call_plan_out;")


if __name__ == "__main__":
    main()
