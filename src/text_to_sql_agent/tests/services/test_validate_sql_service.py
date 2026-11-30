import pytest

from text_to_sql_agent.app.core.exceptions import (
    SQLParseError,
    SQLPolicyError,
    SQLSchemaError,
    SQLAuthorizationError,
    SQLValidationError
)
from text_to_sql_agent.app.services.validate_sql_service import validate_sql


def test_validate_sql_accepts_select_and_applies_limit():
    sql = validate_sql(
        "SELECT customer_name FROM public.customers",
        dialect="postgres",
        allowed_tables=frozenset({"customers"}),
        schema="public",
    )

    assert "public.customers" in sql
    assert "LIMIT 100" in sql


@pytest.mark.parametrize(
    ("sql", "exception"),
    [
        ("SELECT * FROM", SQLParseError),
        ("DELETE FROM customers", SQLPolicyError),
        ("DROP TABLE customers", SQLPolicyError),
        ("SELECT * FROM customers; SELECT * FROM orders", SQLPolicyError),
        ("SELECT * FROM secret_data", SQLAuthorizationError),
        ("SELECT pg_sleep(1)", SQLPolicyError),
    ],
)
def test_validate_sql_raises_specific_errors(sql, exception):
    with pytest.raises(exception):
        validate_sql(
            sql,
            dialect="postgres",
            allowed_tables=frozenset({"customers"}),
            schema="public",
        )


def test_validate_sql_requires_schema_for_table_allowlist():
    with pytest.raises(SQLAuthorizationError, match="target schema is required"):
        validate_sql(
            "SELECT customer_name FROM customers",
            allowed_tables=frozenset({"customers"}),
        )


@pytest.mark.parametrize(
    ("limit_clause", "expected_limit"),
    [
        ("LIMIT 10", "LIMIT 10"),
        ("LIMIT 100", "LIMIT 100"),
        ("LIMIT 101", "LIMIT 100"),
        ("LIMIT ALL", "LIMIT 100"),
    ],
)
def test_validate_sql_preserves_or_caps_row_limit(limit_clause, expected_limit):
    sql = validate_sql(
        f"SELECT customer_name FROM customers {limit_clause}",
        allowed_tables=frozenset({"customers"}),
        schema="public",
    )

    assert expected_limit in sql


def test_validate_sql_rejects_disallowed_table_inside_cte():
    with pytest.raises(SQLAuthorizationError, match="unavailable table or view"):
        validate_sql(
            "WITH customer_data AS (SELECT * FROM secret_data) "
            "SELECT * FROM customer_data",
            allowed_tables=frozenset({"customers"}),
            schema="public",
        )
