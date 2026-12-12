import logging

from google.api_core.exceptions import GoogleAPICallError
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.types import interrupt

from agent.bq import BigQueryRunner, QueryTooLarge
from agent.config import TABLES
from agent.reports import ReportStore
from agent.sanitize import sanitize_result
from agent.sql_guard import SQLGuardError, prepare_sql

log = logging.getLogger(__name__)

MAX_ROWS_TO_LLM = 50


def short_error(e: Exception) -> str:
    # bigquery errors carry job ids and urls, the model only needs the first line
    msg = getattr(e, "message", None) or str(e)
    return msg.strip().splitlines()[0][:300]


def make_tools(bq: BigQueryRunner, user, reports: ReportStore):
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
            safe_sql = prepare_sql(sql, user)
        except SQLGuardError as e:
            log.info("query blocked: %s", e)
            return f"BLOCKED: {e}"
        try:
            df = bq.execute_query(safe_sql)
        except QueryTooLarge as e:
            return f"ERROR: {e}"
        except GoogleAPICallError as e:
            log.warning("query failed: %s", e)
            return f"ERROR: {short_error(e)}. Fix the SQL and try again."
        if df.empty:
            return ("Query returned 0 rows. Check the filter values (status names, date range, spelling) "
                    "before telling the user there is no data.")
        df, notes = sanitize_result(df)
        if df.empty:
            return "All rows were hidden by privacy rules. " + "; ".join(notes)
        text = df.head(MAX_ROWS_TO_LLM).to_markdown(index=False)
        if len(df) > MAX_ROWS_TO_LLM:
            text += f"\n({len(df)} rows total, showing first {MAX_ROWS_TO_LLM})"
        if notes:
            text += "\nNote: " + "; ".join(notes)
        return text

    @tool
    def save_report(title: str, body: str, config: RunnableConfig) -> str:
        """Save a finished report to the user's Saved Reports library. Use when the user asks to save a report."""
        conv = config["configurable"]["thread_id"]
        r = reports.save(user.user_id, conv, title, body)
        return f"Saved report #{r.id} '{r.title}'"

    @tool
    def list_reports(search: str = "", only_this_conversation: bool = False, config: RunnableConfig = None) -> str:
        """List the user's saved reports. Optional text search in title/body, or only reports from this conversation."""
        conv = config["configurable"]["thread_id"] if only_this_conversation else None
        found = reports.find(user.user_id, search or None, conv)
        if not found:
            return "No saved reports found."
        return "\n".join(f"#{r.id} {r.title} ({r.created_at[:10]})" for r in found)

    @tool
    def delete_reports(search: str = "", only_this_conversation: bool = False, config: RunnableConfig = None) -> str:
        """Delete the user's saved reports that match a text search (e.g. a client name),
        or all reports from this conversation. The user will be asked to confirm before anything is deleted."""
        conv = config["configurable"]["thread_id"] if only_this_conversation else None
        found = reports.find(user.user_id, search or None, conv)
        if not found:
            return "No matching reports, nothing to delete."

        answer = interrupt({
            "action": "delete_reports",
            "count": len(found),
            "reports": [{"id": r.id, "title": r.title, "created_at": r.created_at} for r in found],
        })
        if str(answer).strip().lower() != "yes":
            return "User did not confirm. Nothing was deleted."

        deleted = reports.delete(user.user_id, [r.id for r in found])
        return f"Deleted {deleted} report(s)."

    return [get_schema, run_sql, save_report, list_reports, delete_reports]
