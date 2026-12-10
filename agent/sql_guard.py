import sqlglot
from sqlglot import exp

from agent.config import DATASET, TABLES

PII_COLUMNS = {
    "first_name", "last_name", "email",
    "street_address", "postal_code",
    "latitude", "longitude", "user_geom",
}

FORBIDDEN = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create,
    exp.Drop, exp.Alter, exp.Command, exp.TruncateTable,
)


class SQLGuardError(Exception):
    pass


def _table_name(t: exp.Table) -> str:
    project = t.catalog
    dataset = t.db
    if dataset and f"{project}.{dataset}" != DATASET:
        raise SQLGuardError(f"Only tables from `{DATASET}` are allowed, got `{t.sql('bigquery')}`")
    return t.name


def check_sql(sql: str) -> exp.Expression:
    """Parse and validate a query. Returns the parsed tree or raises SQLGuardError."""
    try:
        statements = sqlglot.parse(sql, read="bigquery")
    except sqlglot.errors.ParseError as e:
        raise SQLGuardError(f"SQL syntax error: {e}") from e

    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise SQLGuardError("Only one statement per query is allowed")
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise SQLGuardError("Only SELECT queries are allowed")
    if any(tree.find_all(*FORBIDDEN)):
        raise SQLGuardError("Only SELECT queries are allowed")

    cte_names = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    used_tables = set()
    for t in tree.find_all(exp.Table):
        if not t.db and t.name in cte_names:
            continue
        name = _table_name(t)
        if name not in TABLES:
            raise SQLGuardError(f"Table `{name}` is not allowed. Allowed: {', '.join(TABLES)}")
        used_tables.add(name)

    for col in tree.find_all(exp.Column):
        if col.name.lower() in PII_COLUMNS:
            raise SQLGuardError(
                f"Column `{col.name}` contains personal data and can't be used. "
                "Use aggregates by city, state, country, age, gender or traffic_source instead."
            )

    if "users" in used_tables:
        for star in tree.find_all(exp.Star):
            if isinstance(star.parent, exp.Count):
                continue
            raise SQLGuardError("SELECT * is not allowed on queries with the users table, list the columns")

    return tree
