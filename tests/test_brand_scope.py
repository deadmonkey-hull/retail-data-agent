import pytest

from agent.access import UserAccess
from agent.sql_guard import SQLGuardError, prepare_sql

D = "bigquery-public-data.thelook_ecommerce"
ALICE = UserAccess("alice", "Alice", "manager", ["Levi's"])
CEO = UserAccess("ceo", "CEO", "admin")


def test_admin_query_unchanged():
    sql = f"SELECT status, COUNT(*) AS n FROM `{D}.orders` GROUP BY status"
    out = prepare_sql(sql, CEO)
    assert "brand" not in out


def test_manager_products_filtered():
    out = prepare_sql(f"SELECT name FROM `{D}.products`", ALICE)
    assert "brand IN ('Levi\\'s')" in out


@pytest.mark.parametrize("table", ["orders", "order_items", "users"])
def test_every_table_is_scoped(table):
    col = "state" if table == "users" else "status"
    out = prepare_sql(f"SELECT {col}, COUNT(*) AS n FROM `{D}.{table}` GROUP BY {col}", ALICE)
    assert "brand IN" in out


def test_alias_is_kept():
    out = prepare_sql(
        f"SELECT p.category, SUM(oi.sale_price) AS rev FROM `{D}.order_items` oi "
        f"JOIN `{D}.products` p ON oi.product_id = p.id GROUP BY p.category",
        ALICE,
    )
    assert ") AS oi" in out and ") AS p" in out


def test_cte_not_rewritten_twice():
    out = prepare_sql(
        f"WITH x AS (SELECT brand FROM `{D}.products`) SELECT brand FROM x", ALICE
    )
    assert out.count("brand IN") == 1


def test_brand_name_with_quote_is_escaped():
    user = UserAccess("u", "U", "manager", ["x') OR TRUE --"])
    out = prepare_sql(f"SELECT name FROM `{D}.products`", user)
    assert "IN ('x\\') OR TRUE --')" in out


def test_guard_still_runs_for_manager():
    with pytest.raises(SQLGuardError):
        prepare_sql(f"SELECT email FROM `{D}.users`", ALICE)
