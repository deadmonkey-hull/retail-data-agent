"""Quick check that BigQuery access works."""
from agent.bq import BigQueryRunner
from agent.config import get_settings

if __name__ == "__main__":
    s = get_settings()
    bq = BigQueryRunner(s.gcp_project, s.max_bytes_billed)
    print(bq.describe_dataset())
    print(bq.execute_query(f"SELECT COUNT(*) AS n FROM `{bq.dataset_id}.orders`"))
