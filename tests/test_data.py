"""The synthetic data: volume, layout, and the planted scenarios."""
import os

import pyarrow.parquet as pq

from traceiq.db import CALL_PLAN_TABLES, DATA_DIR, query


def test_volume_and_territories():
    n = query("SELECT COUNT(*) AS n, COUNT(DISTINCT territory) AS t FROM jib_aws.inp_cppa_srchb_univ")[0]
    assert 200_000 <= n["n"] <= 300_000
    assert 3_800 <= n["t"] <= 4_200


def test_targets_and_non_targets_present():
    r = query("SELECT cp_tgt_flag, COUNT(*) AS n FROM jib_aws.iconnect_final_call_plan_out GROUP BY 1")
    flags = {x["cp_tgt_flag"]: x["n"] for x in r}
    assert set(flags) == {"TRUE", "FALSE"} and 0.55 < flags["TRUE"] / sum(flags.values()) < 0.8


def test_files_per_team_sorted_by_territory():
    for t in CALL_PLAN_TABLES:
        folder = os.path.join(DATA_DIR, t)
        for f in os.listdir(folder):
            terr = pq.read_table(os.path.join(folder, f), columns=["territory"]).column(0).to_pylist()
            assert terr == sorted(terr), f"{t}/{f} is not sorted by territory"
            assert os.path.getsize(os.path.join(folder, f)) < 100 * 1024 * 1024


def test_lookup_and_names():
    assert query("SELECT COUNT(*) AS n FROM jib_aws.jnj_territory_index")[0]["n"] > 200_000
    assert query("SELECT COUNT(*) AS n FROM jib_aws.hcp_master WHERE full_name LIKE 'Dr. %'")[0]["n"] > 100_000


def test_all_columns_are_strings_in_pipeline_tables():
    for t in CALL_PLAN_TABLES:
        f = os.listdir(os.path.join(DATA_DIR, t))[0]
        schema = pq.read_schema(os.path.join(DATA_DIR, t, f))
        assert all(str(x.type) in ("string", "large_string") for x in schema), t
