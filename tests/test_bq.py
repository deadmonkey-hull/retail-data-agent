import pandas as pd
import pytest

from agent.bq import BigQueryRunner, QueryTooLarge


class FakeJob:
    def __init__(self, scanned):
        self.total_bytes_processed = scanned

    def result(self):
        return self

    def to_dataframe(self, **kwargs):
        return pd.DataFrame({"x": [1]})


class FakeClient:
    def __init__(self, scanned):
        self.scanned = scanned
        self.calls = []

    def query(self, sql, job_config=None):
        self.calls.append("dry" if job_config.dry_run else "run")
        return FakeJob(self.scanned)


def runner(scanned, limit=1_000_000_000):
    r = BigQueryRunner.__new__(BigQueryRunner)
    r.client = FakeClient(scanned)
    r.max_bytes_billed = limit
    return r


def test_dry_run_before_query():
    r = runner(10_000)
    df = r.execute_query("SELECT 1")
    assert len(df) == 1
    assert r.client.calls == ["dry", "run"]


def test_big_query_is_not_run():
    r = runner(5_000_000_000)
    with pytest.raises(QueryTooLarge, match="5.0 GB"):
        r.execute_query("SELECT * FROM big")
    assert r.client.calls == ["dry"]
