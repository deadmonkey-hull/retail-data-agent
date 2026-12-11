import logging

import pandas as pd
from google.cloud import bigquery

from agent.config import DATASET, TABLES

log = logging.getLogger(__name__)


class BigQueryRunner:
    # based on bq_client.py from the assignment

    def __init__(self, project_id: str | None = None, max_bytes_billed: int = 2_000_000_000):
        self.client = bigquery.Client(project=project_id)
        self.dataset_id = DATASET
        self.max_bytes_billed = max_bytes_billed

    def execute_query(self, sql: str) -> pd.DataFrame:
        job_config = bigquery.QueryJobConfig(maximum_bytes_billed=self.max_bytes_billed)
        job = self.client.query(sql, job_config=job_config)
        # the storage api only helps for big results, ours are small
        df = job.result().to_dataframe(create_bqstorage_client=False)
        log.info("query returned %d rows", len(df))
        return df

    def get_table_schema(self, table_name: str) -> list[dict]:
        table = self.client.get_table(f"{self.dataset_id}.{table_name}")
        return [
            {"name": f.name, "type": f.field_type, "description": f.description or ""}
            for f in table.schema
        ]

    def describe_dataset(self) -> str:
        lines = []
        for t in TABLES:
            cols = ", ".join(f"{c['name']} {c['type']}" for c in self.get_table_schema(t))
            lines.append(f"{t}({cols})")
        return "\n".join(lines)
