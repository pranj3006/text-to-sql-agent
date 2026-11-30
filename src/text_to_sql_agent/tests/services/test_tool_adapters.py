from types import SimpleNamespace

import pytest

from text_to_sql_agent.app.services.search_schema_service import search_schema_tool_call
from text_to_sql_agent.app.services.validate_sql_service import validate_sql_tool_call
from text_to_sql_agent.app.services.execute_sql_service import execute_sql_tool_call


class FakeMCPClient:
    def __init__(self, results):
        self.results = results
        self.calls = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        return self.results[name]


@pytest.mark.asyncio
async def test_search_schema_adapter_converts_documents():
    client = FakeMCPClient({
        "search_schema": SimpleNamespace(
            isError=False,
            structured_content={
                "documents": [{
                    "document_id": "table_customers",
                    "category": "table",
                    "title": "Customers",
                    "content": "Table: customers",
                }]
            },
        )
    })

    result = await search_schema_tool_call("List customers", client)

    assert result["isError"] is False
    assert result["relevant_documents"][0].document_id == "table_customers"


@pytest.mark.asyncio
async def test_validate_adapter_returns_normalized_sql():
    client = FakeMCPClient({
        "validate_sql_tool": SimpleNamespace(
            isError=False,
            structured_content={
                "valid": True,
                "normalized_sql": "SELECT customer_name FROM customers LIMIT 100",
            },
        )
    })

    result = await validate_sql_tool_call("SELECT customer_name FROM customers", client)

    assert result["validated_sql"].endswith("LIMIT 100")
    assert result["isError"] is False
    assert client.calls == [
        (
            "validate_sql_tool",
            {"sql": "SELECT customer_name FROM customers"},
        )
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error_code", "error_category"),
    [
        ("sql_parse_error", "sql_syntax"),
        ("sql_schema_error", "sql_schema"),
        ("sql_policy_error", "sql_policy"),
        ("sql_authorization_error", "authorization"),
        ("unexpected_code", "sql_validation"),
    ],
)
async def test_validate_adapter_returns_structured_validation_error(
    error_code,
    error_category,
):
    client = FakeMCPClient({
        "validate_sql_tool": SimpleNamespace(
            isError=False,
            structured_content={
                "valid": False,
                "error": "Query is not allowed",
                "error_code": error_code,
            },
        )
    })

    result = await validate_sql_tool_call("DELETE FROM customers", client)

    assert result["isError"] is True
    assert result["error"] == {
        "code": error_code,
        "category": error_category,
        "message": "Query is not allowed",
    }


@pytest.mark.asyncio
async def test_validate_adapter_returns_mcp_transport_error():
    client = FakeMCPClient({
        "validate_sql_tool": SimpleNamespace(
            isError=True,
            content=[SimpleNamespace(text="Validator unavailable")],
        )
    })

    result = await validate_sql_tool_call("SELECT 1", client)

    assert result["isError"] is True
    assert result["error"] == {
        "code": "mcp_tool_error",
        "category": "infrastructure",
        "message": "Validator unavailable",
    }


@pytest.mark.asyncio
async def test_execute_adapter_returns_result():
    client = FakeMCPClient({
        "execute_readonly_sql": SimpleNamespace(
            isError=False,
            structured_content={
                "success": True,
                "sql": "SELECT customer_name FROM customers LIMIT 100",
                "columns": ["customer_name"],
                "rows": [{"customer_name": "Alice"}],
                "row_count": 1,
                "error": None,
                "error_code": None,
                "error_category": None,
            },
        )
    })

    result = await execute_sql_tool_call(
        "SELECT customer_name FROM customers",
        client,
        question="List customers",
    )

    assert result["isError"] is False
    assert result["rows"] == [{"customer_name": "Alice"}]
    assert result["error_code"] is None
    assert result["error_category"] is None
    assert client.calls == [
        (
            "execute_readonly_sql",
            {"sql": "SELECT customer_name FROM customers"},
        )
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("structured_content", "expected_error"),
    [
        (
            {
                "success": False,
                "error": "Column unavailable",
                "error_code": "sql_schema_error",
                "error_category": "sql_schema",
            },
            {
                "code": "sql_schema_error",
                "category": "sql_schema",
                "message": "Column unavailable",
            },
        ),
        (
            {"success": False, "error": "Execution failed"},
            {
                "code": "database_execution_error",
                "category": "database",
                "message": "Execution failed",
            },
        ),
    ],
)
async def test_execute_adapter_returns_structured_execution_error(
    structured_content,
    expected_error,
):
    client = FakeMCPClient({
        "execute_readonly_sql": SimpleNamespace(
            isError=False,
            structured_content=structured_content,
        )
    })

    result = await execute_sql_tool_call("SELECT 1", client)

    assert result["isError"] is True
    assert result["error"] == expected_error


@pytest.mark.asyncio
async def test_execute_adapter_returns_mcp_transport_error():
    client = FakeMCPClient({
        "execute_readonly_sql": SimpleNamespace(
            is_error=True,
            content=[SimpleNamespace(text="Executor unavailable")],
        )
    })

    result = await execute_sql_tool_call("SELECT 1", client, question="Run query")

    assert result["isError"] is True
    assert result["error"] == {
        "code": "mcp_tool_error",
        "category": "infrastructure",
        "message": "Executor unavailable",
    }
    assert result["question"] == "Run query"
