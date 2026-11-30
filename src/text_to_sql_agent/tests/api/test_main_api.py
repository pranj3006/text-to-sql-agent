from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

import text_to_sql_agent.app.main as main
from text_to_sql_agent.app.agent.graph import nodes as graph_nodes
from text_to_sql_agent.app.schemas.graph_request_schema import (
    TextToSQLResponse,
)


class MockMCPClient:
    def __init__(self) -> None:
        self.list_tools_calls = 0
        self.tool_calls: list[tuple[str, dict[str, object]]] = []

    async def __aenter__(self) -> "MockMCPClient":
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        pass

    async def list_tools(self) -> set[str]:
        self.list_tools_calls += 1
        return {"search_schema", "health_check"}

    async def call_tool(
        self,
        tool_name: str,
        arguments: dict[str, object],
    ) -> SimpleNamespace:
        self.tool_calls.append((tool_name, arguments))
        return SimpleNamespace(
            structured_content={
                "documents": [
                    {
                        "document_id": "table_orders",
                        "category": "table",
                        "title": "Orders",
                        "content": "Contains customer order information.",
                    }
                ],
                "count": 1,
            }
        )


@pytest.fixture
def api_mocks(monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, MockMCPClient]:
    mcp_client = MockMCPClient()

    monkeypatch.setattr(main, "MCPClient", lambda _server_params: mcp_client)
    monkeypatch.setattr(main, "ensure_pgvector_extension", AsyncMock())
    monkeypatch.setattr(main, "dispose_query_database_engine", Mock())
    monkeypatch.setattr(type(main.engine), "dispose", AsyncMock())

    return TestClient(main.app), mcp_client


def test_health(api_mocks: tuple[TestClient, MockMCPClient]):
    test_client, _mcp_client = api_mocks

    with test_client:
        response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_graph_view_serves_html_from_visualizer_output_directory(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    test_client, _mcp_client = api_mocks
    output_dir = tmp_path / "graphs"
    output_dir.mkdir()
    (output_dir / "sales.html").write_text(
        "<html>graph</html>",
        encoding="utf-8",
    )
    monkeypatch.setattr(main.visualizer, "output_dir", output_dir)

    with test_client:
        response = test_client.get("/graphs/sales/view")

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert response.text == "<html>graph</html>"


def test_graph_view_returns_404_when_html_is_missing(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    test_client, _mcp_client = api_mocks
    monkeypatch.setattr(main.visualizer, "output_dir", tmp_path)

    with test_client:
        response = test_client.get("/graphs/missing/view")

    assert response.status_code == 404


def test_visualize_graph_returns_absolute_view_url(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
):
    test_client, _mcp_client = api_mocks
    monkeypatch.setattr(main, "build_graph", Mock(return_value=object()))
    monkeypatch.setattr(
        main.visualizer,
        "generate",
        Mock(
            return_value={
                "graph_name": "sales_graph",
                "html_path": "artifacts/graphs/sales_graph.html",
                "generated_at": "2026-11-30T00:00:00+00:00",
            }
        ),
    )

    with test_client:
        response = test_client.post(
            "/graphs/sales/visualize",
            headers={"host": "graphs.example.test:8080"},
        )

    assert response.status_code == 200
    assert response.json()["view_url"] == (
        "http://graphs.example.test:8080/graphs/sales_graph/view"
    )


def test_query_success(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
):
    test_client, _mcp_client = api_mocks
    answer_question = Mock(
        return_value={
            "sql": "SELECT COUNT(*) AS order_count FROM orders",
            "rows": [{"order_count": 4}],
        }
    )
    monkeypatch.setattr(main, "answer_question", answer_question)

    with test_client:
        response = test_client.post(
            "/query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json()["rows"] == [{"order_count": 4}]
    answer_question.assert_called_once_with("How many orders are there?")


@pytest.mark.parametrize(
    ("side_effect", "expected_status", "expected_detail"),
    [
        (ValueError("Unsafe generated SQL"), 400, "Unsafe generated SQL"),
        (
            RuntimeError("database unavailable"),
            500,
            "Unable to generate or execute the query.",
        ),
    ],
)
def test_query_errors(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
    side_effect: Exception,
    expected_status: int,
    expected_detail: str,
):
    test_client, _mcp_client = api_mocks
    monkeypatch.setattr(main, "answer_question", Mock(side_effect=side_effect))

    with test_client:
        response = test_client.post(
            "/query",
            json={"question": "List all orders"},
        )

    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail


def test_mcp_tools_uses_shared_mcp_client(
    api_mocks: tuple[TestClient, MockMCPClient],
):
    test_client, mcp_client = api_mocks

    with test_client:
        response = test_client.get("/mcp/tools")
        assert main.app.state.mcp_client is mcp_client

    assert response.status_code == 200
    assert response.json() == {
        "tools": ["health_check", "search_schema"],
        "count": 2,
    }
    assert mcp_client.list_tools_calls == 1


def test_mcp_schema_search_uses_shared_mcp_client(
    api_mocks: tuple[TestClient, MockMCPClient],
):
    test_client, mcp_client = api_mocks

    with test_client:
        response = test_client.get(
            "/mcp/schema-search",
            params={"query": "orders"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "documents": [
            {
                "document_id": "table_orders",
                "category": "table",
                "title": "Orders",
                "content": "Contains customer order information.",
            }
        ],
        "count": 1,
    }
    assert mcp_client.tool_calls == [
        ("search_schema", {"query": "orders", "limit": 5})
    ]


def test_mcp_schema_search_rejects_missing_query(
    api_mocks: tuple[TestClient, MockMCPClient],
):
    test_client, _mcp_client = api_mocks

    with test_client:
        response = test_client.get("/mcp/schema-search")

    assert response.status_code == 422


def test_mcp_query_success(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
):
    test_client, mcp_client = api_mocks
    answer_query = AsyncMock(
        return_value=SimpleNamespace(
            structured_content={
                "sql": "SELECT COUNT(*) AS order_count FROM orders",
                "row_count": 1,
                "rows": [{"order_count": 4}],
            }
        )
    )
    monkeypatch.setattr(main, "answer_query", answer_query)

    with test_client:
        response = test_client.request(
            "GET",
            "/mcp/query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json()["row_count"] == 1
    answer_query.assert_awaited_once_with(
        client=mcp_client,
        question="How many orders are there?",
    )


@pytest.mark.parametrize(
    ("side_effect", "expected_status", "expected_detail"),
    [
        (ValueError("Invalid question"), 400, "Invalid question"),
        (
            RuntimeError("MCP unavailable"),
            500,
            "Unable to generate or execute the query.",
        ),
    ],
)
def test_mcp_query_errors(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
    side_effect: Exception,
    expected_status: int,
    expected_detail: str,
):
    test_client, _mcp_client = api_mocks
    monkeypatch.setattr(
        main,
        "answer_query",
        AsyncMock(side_effect=side_effect),
    )

    with test_client:
        response = test_client.request(
            "GET",
            "/mcp/query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail


def test_mcp_graph_query_success(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
):
    test_client, mcp_client = api_mocks
    process_question = AsyncMock(
        return_value=TextToSQLResponse(
            success=True,
            question="How many orders are there?",
            generated_sql="SELECT COUNT(*) AS order_count FROM orders",
            validated_sql="SELECT COUNT(*) AS order_count FROM orders",
            query_result={"row_count": 1, "rows": [{"order_count": 4}]},
        )
    )
    monkeypatch.setattr(main, "process_question", process_question)

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "question": "How many orders are there?",
        "generated_sql": "SELECT COUNT(*) AS order_count FROM orders",
        "validated_sql": "SELECT COUNT(*) AS order_count FROM orders",
        "query_result": {
            "row_count": 1,
            "rows": [{"order_count": 4}],
        },
        "error": None,
        "retry_count": 0,
        "retry_history": [],
    }
    process_question.assert_awaited_once_with(
        client=mcp_client,
        question="How many orders are there?",
    )


@pytest.fixture
def graph_stage_mocks(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    mocks = SimpleNamespace(
        search=AsyncMock(
            return_value={"isError": False, "relevant_documents": []}
        ),
        generate=Mock(return_value="SELECT COUNT(*) FROM orders"),
        validate=AsyncMock(
            return_value={
                "isError": False,
                "validated_sql": "SELECT COUNT(*) FROM public.orders LIMIT 100",
            }
        ),
        execute=AsyncMock(
            return_value={
                "isError": False,
                "row_count": 1,
                "rows": [{"count": 4}],
            }
        ),
    )
    monkeypatch.setattr(graph_nodes, "search_schema_tool_call", mocks.search)
    monkeypatch.setattr(graph_nodes, "generate_sql", mocks.generate)
    monkeypatch.setattr(graph_nodes, "validate_sql_tool_call", mocks.validate)
    monkeypatch.setattr(graph_nodes, "execute_sql_tool_call", mocks.execute)
    return mocks


def test_graph_query_runs_successful_api_workflow(
    api_mocks: tuple[TestClient, MockMCPClient],
    graph_stage_mocks: SimpleNamespace,
):
    test_client, mcp_client = api_mocks

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "question": "How many orders are there?",
        "generated_sql": "SELECT COUNT(*) FROM orders",
        "validated_sql": "SELECT COUNT(*) FROM public.orders LIMIT 100",
        "query_result": {
            "isError": False,
            "row_count": 1,
            "rows": [{"count": 4}],
        },
        "error": None,
        "retry_count": 0,
        "retry_history": [],
    }
    graph_stage_mocks.search.assert_awaited_once()
    graph_stage_mocks.generate.assert_called_once()
    graph_stage_mocks.validate.assert_awaited_once()
    graph_stage_mocks.execute.assert_awaited_once()
    assert graph_stage_mocks.search.await_args.kwargs["client"] is mcp_client


def test_graph_query_returns_schema_retrieval_failure(
    api_mocks: tuple[TestClient, MockMCPClient],
    graph_stage_mocks: SimpleNamespace,
):
    test_client, _mcp_client = api_mocks
    graph_stage_mocks.search.return_value = {
        "isError": True,
        "error": "Schema search unavailable",
    }

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert response.json()["error"] == {
        "stage": "schema_retrieval",
        "message": "Schema search unavailable",
        "retryable": False,
    }
    graph_stage_mocks.generate.assert_not_called()
    graph_stage_mocks.validate.assert_not_awaited()
    graph_stage_mocks.execute.assert_not_awaited()


def test_graph_query_returns_sql_generation_failure(
    api_mocks: tuple[TestClient, MockMCPClient],
    graph_stage_mocks: SimpleNamespace,
):
    test_client, _mcp_client = api_mocks
    graph_stage_mocks.generate.side_effect = RuntimeError("SQL model unavailable")

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert response.json()["error"] == {
        "stage": "sql_generation",
        "message": "SQL model unavailable",
        "retryable": False,
    }
    assert response.json()["generated_sql"] is None
    graph_stage_mocks.validate.assert_not_awaited()
    graph_stage_mocks.execute.assert_not_awaited()


def test_graph_query_preserves_generated_sql_on_validation_failure(
    api_mocks: tuple[TestClient, MockMCPClient],
    graph_stage_mocks: SimpleNamespace,
):
    test_client, _mcp_client = api_mocks
    graph_stage_mocks.validate.return_value = {
        "isError": True,
        "error": {
            "code": "sql_policy_error",
            "category": "sql_policy",
            "message": "SQL is not allowed",
        },
    }

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert response.json()["generated_sql"] == "SELECT COUNT(*) FROM orders"
    assert response.json()["validated_sql"] is None
    assert response.json()["error"] == {
        "stage": "sql_validation",
        "message": "SQL is not allowed",
        "retryable": False,
    }
    graph_stage_mocks.execute.assert_not_awaited()


def test_graph_query_preserves_validated_sql_on_execution_failure(
    api_mocks: tuple[TestClient, MockMCPClient],
    graph_stage_mocks: SimpleNamespace,
):
    test_client, _mcp_client = api_mocks
    graph_stage_mocks.execute.return_value = {
        "isError": True,
        "error": {
            "code": "database_connection_error",
            "category": "infrastructure",
            "message": "Database unavailable",
        },
    }

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == 200
    assert response.json()["success"] is False
    assert response.json()["generated_sql"] == "SELECT COUNT(*) FROM orders"
    assert response.json()["validated_sql"] == (
        "SELECT COUNT(*) FROM public.orders LIMIT 100"
    )
    assert response.json()["error"] == {
        "stage": "sql_execution",
        "message": "Database unavailable",
        "retryable": False,
    }


def test_graph_query_rejects_empty_question(
    api_mocks: tuple[TestClient, MockMCPClient],
    graph_stage_mocks: SimpleNamespace,
):
    test_client, _mcp_client = api_mocks

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": ""},
        )

    assert response.status_code == 422
    graph_stage_mocks.search.assert_not_awaited()


@pytest.mark.parametrize(
    ("side_effect", "expected_status", "expected_detail"),
    [
        (ValueError("Invalid question"), 400, "Invalid question"),
        (
            RuntimeError("graph unavailable"),
            500,
            "Unable to generate or execute the query.",
        ),
    ],
)
def test_mcp_graph_query_errors(
    api_mocks: tuple[TestClient, MockMCPClient],
    monkeypatch: pytest.MonkeyPatch,
    side_effect: Exception,
    expected_status: int,
    expected_detail: str,
):
    test_client, _mcp_client = api_mocks
    monkeypatch.setattr(
        main,
        "process_question",
        AsyncMock(side_effect=side_effect),
    )

    with test_client:
        response = test_client.post(
            "/mcp/graph_query",
            json={"question": "How many orders are there?"},
        )

    assert response.status_code == expected_status
    assert response.json()["detail"] == expected_detail
