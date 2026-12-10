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


def _brand_list(brands: list[str]) -> str:
    return ", ".join(exp.Literal.string(b).sql("bigquery") for b in brands)


def _scoped_source(table: str, brands: list[str]) -> str:
    b = _brand_list(brands)
    items = (
        f"SELECT oi.* FROM `{DATASET}.order_items` oi "
        f"JOIN `{DATASET}.products` p ON oi.product_id = p.id WHERE p.brand IN ({b})"
    )
    if table == "products":
        return f"SELECT * FROM `{DATASET}.products` WHERE brand IN ({b})"
    if table == "order_items":
        return items
    if table == "orders":
        return f"SELECT * FROM `{DATASET}.orders` WHERE order_id IN (SELECT order_id FROM ({items}))"
    if table == "users":
        return f"SELECT * FROM `{DATASET}.users` WHERE id IN (SELECT user_id FROM ({items}))"
    raise SQLGuardError(f"no scope rule for table {table}")


def apply_brand_scope(tree: exp.Expression, brands: list[str]) -> exp.Expression:
    """Replace every dataset table with a subquery limited to the user's brands.

    The model never sees this rewrite, so it can't remove the filter.
    """
    cte_names = {c.alias_or_name for c in tree.find_all(exp.CTE)}

    def rewrite(node):
        if isinstance(node, exp.Table) and not (not node.db and node.name in cte_names):
            alias = node.alias or node.name
            sub = sqlglot.parse_one(_scoped_source(node.name, brands), read="bigquery")
            return exp.Subquery(this=sub, alias=exp.TableAlias(this=exp.to_identifier(alias)))
        return node

    return tree.transform(rewrite)


def prepare_sql(sql: str, user) -> str:
    """Validate the query and add the access filter for this user."""
    tree = check_sql(sql)
    if not user.sees_all:
        tree = apply_brand_scope(tree, user.brands)
    return tree.sql("bigquery")
