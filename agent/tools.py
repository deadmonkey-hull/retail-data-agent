import logging

from langchain_core.tools import tool

from agent.bq import BigQueryRunner
from agent.config import TABLES

log = logging.getLogger(__name__)

MAX_ROWS_TO_LLM = 50


def make_tools(bq: BigQueryRunner):
    @tool
    def get_schema(table: str = "") -> str:
        """Get columns of the dataset tables. Pass a table name or leave empty for all tables."""
        if table and table not in TABLES:
            return f"Unknown table '{table}'. Available: {', '.join(TABLES)}"
        if table:
            cols = bq.get_table_schema(table)
            return "\n".join(f"{c['name']} {c['type']}" for c in cols)
        return bq.describe_dataset()

    @tool
    def run_sql(sql: str) -> str:
        """Run a BigQuery Standard SQL SELECT query on the thelook_ecommerce dataset and get the result as a table."""
        try:
            df = bq.execute_query(sql)
        except Exception as e:
            log.warning("query failed: %s", e)
            return f"ERROR: {e}"
        if df.empty:
            return "Query returned 0 rows."
        text = df.head(MAX_ROWS_TO_LLM).to_markdown(index=False)
        if len(df) > MAX_ROWS_TO_LLM:
            text += f"\n({len(df)} rows total, showing first {MAX_ROWS_TO_LLM})"
        return text

    return [get_schema, run_sql]
