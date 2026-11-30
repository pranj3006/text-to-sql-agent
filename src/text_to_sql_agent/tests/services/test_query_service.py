from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from text_to_sql_agent.app.services import query_service


class FakeMCPClient:
    async def call_tool(self, name, arguments):
        if name == "search_schema":
            return SimpleNamespace(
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
        if name == "validate_sql_tool":
            return SimpleNamespace(
                isError=False,
                structured_content={
                    "valid": True,
                    "normalized_sql": "SELECT customer_name FROM customers LIMIT 100",
                },
            )
        if name == "execute_readonly_sql":
            return SimpleNamespace(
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
        raise AssertionError(f"Unexpected tool: {name}")


@pytest.mark.asyncio
async def test_answer_query_orchestrates_service_adapters(monkeypatch):
    monkeypatch.setattr(
        query_service,
        "generate_sql",
        lambda question, documents, *, engine: (
            "SELECT customer_name FROM customers"
        ),
    )

    result = await query_service.answer_query(
        "List customers",
        FakeMCPClient(),
        engine=SimpleNamespace(),
    )

    assert result["isError"] is False
    assert result["rows"] == [{"customer_name": "Alice"}]
    assert result["error_code"] is None
    assert result["error_category"] is None


@pytest.mark.parametrize(
    (
        "graph_result",
        "expected_success",
        "expected_retry_count",
        "expected_retry_history",
        "expected_error",
    ),
    [
        pytest.param(
            {
                "question": "List customers",
                "error": None,
                "retry_count": 0,
                "retry_history": [],
            },
            True,
            0,
            [],
            None,
            id="initial-sql-succeeds",
        ),
        pytest.param(
            {
                "question": "List customers",
                "error": None,
                "retry_count": 1,
                "retry_history": [{"attempt": 1, "corrected_sql": "SELECT 1"}],
            },
            True,
            1,
            [{"attempt": 1, "corrected_sql": "SELECT 1"}],
            None,
            id="one-correction-succeeds",
        ),
        pytest.param(
            {
                "question": "List customers",
                "error": None,
                "retry_count": 2,
                "retry_history": [
                    {"attempt": 1, "corrected_sql": "SELECT 1"},
                    {"attempt": 2, "corrected_sql": "SELECT 2"},
                ],
            },
            True,
            2,
            [
                {"attempt": 1, "corrected_sql": "SELECT 1"},
                {"attempt": 2, "corrected_sql": "SELECT 2"},
            ],
            None,
            id="two-corrections-succeed",
        ),
        pytest.param(
            {
                "question": "List customers",
                "error": {
                    "stage": "sql_correction",
                    "message": "Correction failed",
                    "retryable": False,
                },
                "retry_count": 1,
                "retry_history": [{"attempt": 1, "corrected_sql": "SELECT 1"}],
            },
            False,
            1,
            [{"attempt": 1, "corrected_sql": "SELECT 1"}],
            {
                "stage": "sql_correction",
                "message": "Correction failed",
                "retryable": False,
            },
            id="correction-fails",
        ),
        pytest.param(
            {
                "question": "List customers",
                "error": {
                    "stage": "sql_generation",
                    "message": "Generation failed",
                    "retryable": False,
                },
                "retry_count": 0,
                "retry_history": [],
            },
            False,
            0,
            [],
            {
                "stage": "sql_generation",
                "message": "Generation failed",
                "retryable": False,
            },
            id="initial-generation-fails",
        ),
    ],
)
@pytest.mark.asyncio
async def test_process_question_preserves_retry_metadata(
    monkeypatch,
    graph_result,
    expected_success,
    expected_retry_count,
    expected_retry_history,
    expected_error,
):
    client = object()
    engine = object()
    graph = Mock()
    graph.ainvoke = AsyncMock(return_value=graph_result)
    build_graph = Mock(return_value=graph)
    monkeypatch.setattr(query_service, "build_graph", build_graph)

    response = await query_service.process_question(
        "List customers",
        client,
        engine=engine,
    )

    assert response.success is expected_success
    assert response.retry_count == expected_retry_count
    assert response.retry_history == expected_retry_history
    actual_error = response.error.model_dump() if response.error else None
    assert actual_error == expected_error
    build_graph.assert_called_once_with(
        client,
        engine=engine,
        sql_generator=query_service.generate_sql_node,
    )
    graph.ainvoke.assert_awaited_once()
    initial_state = graph.ainvoke.await_args.args[0]
    assert initial_state["retry_count"] == 0
    assert initial_state["max_retries"] == 2
    assert initial_state["retry_history"] == []
