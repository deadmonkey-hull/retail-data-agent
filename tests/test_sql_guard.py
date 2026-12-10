import pytest

from agent.sql_guard import SQLGuardError, check_sql

D = "bigquery-public-data.thelook_ecommerce"


def test_simple_select_ok():
    check_sql(f"SELECT status, COUNT(*) FROM `{D}.orders` GROUP BY status")


def test_join_and_cte_ok():
    check_sql(f"""
        WITH rev AS (
          SELECT p.brand, SUM(oi.sale_price) AS revenue
          FROM `{D}.order_items` oi JOIN `{D}.products` p ON oi.product_id = p.id
          GROUP BY p.brand
        )
        SELECT * FROM rev ORDER BY revenue DESC
    """)


@pytest.mark.parametrize("sql", [
    f"DELETE FROM `{D}.orders` WHERE TRUE",
    f"DROP TABLE `{D}.orders`",
    f"INSERT INTO `{D}.orders` (order_id) VALUES (1)",
    f"SELECT 1; DROP TABLE `{D}.orders`",
])
def test_not_select_blocked(sql):
    with pytest.raises(SQLGuardError):
        check_sql(sql)


def test_other_dataset_blocked():
    with pytest.raises(SQLGuardError):
        check_sql("SELECT * FROM `other-project.other.secret`")


def test_unknown_table_blocked():
    with pytest.raises(SQLGuardError):
        check_sql(f"SELECT * FROM `{D}.events`")


@pytest.mark.parametrize("col", ["email", "first_name", "u.last_name", "street_address", "latitude"])
def test_pii_columns_blocked(col):
    with pytest.raises(SQLGuardError, match="personal data"):
        check_sql(f"SELECT {col} FROM `{D}.users` u")


def test_pii_in_where_blocked():
    with pytest.raises(SQLGuardError):
        check_sql(f"SELECT COUNT(*) FROM `{D}.users` WHERE email LIKE '%gmail%'")


def test_star_on_users_blocked():
    with pytest.raises(SQLGuardError):
        check_sql(f"SELECT * FROM `{D}.users`")


def test_aggregates_on_users_ok():
    check_sql(f"SELECT state, COUNT(*) AS n FROM `{D}.users` GROUP BY state")


def test_syntax_error():
    with pytest.raises(SQLGuardError, match="syntax"):
        check_sql("SELEC FROM WHERE")
