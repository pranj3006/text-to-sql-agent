from unittest.mock import AsyncMock, Mock

import pytest
from langgraph.graph import END

from text_to_sql_agent.app.agent.graph import nodes
from text_to_sql_agent.app.agent.graph.graph import build_graph, route_on_error
from text_to_sql_agent.app.agent.graph.state import TextToSQLState
from text_to_sql_agent.app.rag.schema_documents import SchemaDocument


def _initial_state() -> TextToSQLState:
    return TextToSQLState(
        question="How many customers are there?",
        schema_documents=None,
        generated_sql=None,
        validated_sql=None,
        query_result=None,
        error=None,
        response=None,
    )


def test_normalize_workflow_error_from_structured_error():
    error = {
        "code": "sql_syntax_error",
        "category": "validation",
        "message": "Invalid SQL near FROM",
    }

    assert nodes.normalize_workflow_error("sql_validation", error) == {
        "stage": "sql_validation",
        "code": "sql_syntax_error",
        "category": "validation",
        "message": "Invalid SQL near FROM",
        "retryable": True,
    }


@pytest.mark.parametrize(
    "code",
    [
        "sql_parse_error",
        "sql_syntax_error",
        "sql_schema_error",
    ],
)
def test_normalize_workflow_error_marks_sql_errors_retryable(code):
    result = nodes.normalize_workflow_error(
        "sql_execution",
        {"code": code, "message": "SQL error"},
    )

    assert result["retryable"] is True


@pytest.mark.parametrize(
    "code",
    [
        "unknown_error",
        "database_unavailable",
    ],
)
def test_normalize_workflow_error_marks_other_codes_not_retryable(code):
    result = nodes.normalize_workflow_error(
        "sql_execution",
        {"code": code, "category": "execution", "message": "Execution failed"},
    )

    assert result["retryable"] is False


def test_normalize_workflow_error_uses_structured_error_defaults():
    assert nodes.normalize_workflow_error("sql_validation", {}) == {
        "stage": "sql_validation",
        "code": "unknown_error",
        "category": "unknown",
        "message": "An unknown error occurred.",
        "retryable": False,
    }


@pytest.mark.parametrize("error", [RuntimeError("provider unavailable"), "timeout"])
def test_normalize_workflow_error_from_plain_error(error):
    assert nodes.normalize_workflow_error("sql_generation", error) == {
        "stage": "sql_generation",
        "code": "unknown_error",
        "category": "unknown",
        "message": str(error),
        "retryable": False,
    }


def test_route_on_error_ends_when_state_has_error():
    assert route_on_error({"error": {"stage": "sql_generation"}}) == END


@pytest.mark.parametrize("error", [None, {}])
def test_route_on_error_continues_without_error(error):
    assert route_on_error({"error": error}) == "continue"


@pytest.mark.asyncio
async def test_graph_completes_successful_workflow(monkeypatch):
    document = SchemaDocument(
        document_id="table_customers",
        category="table",
        title="Customers",
        content="Contains customer records.",
    )
    validated_sql = "SELECT COUNT(*) FROM public.customers LIMIT 100"
    query_result = {
        "isError": False,
        "columns": ["count"],
        "rows": [{"count": 12}],
        "row_count": 1,
    }
    search = AsyncMock(
        return_value={"isError": False, "relevant_documents": [document]}
    )
    generate = Mock(return_value="SELECT COUNT(*) FROM customers")
    validate = AsyncMock(
        return_value={"isError": False, "validated_sql": validated_sql}
    )
    execute = AsyncMock(return_value=query_result)
    monkeypatch.setattr(nodes, "search_schema_tool_call", search)
    monkeypatch.setattr(nodes, "generate_sql", generate)
    monkeypatch.setattr(nodes, "validate_sql_tool_call", validate)
    monkeypatch.setattr(nodes, "execute_sql_tool_call", execute)
    client = object()

    graph = build_graph(client)
    result = await graph.ainvoke(_initial_state())

    assert result["schema_documents"] == [document]
    assert result["generated_sql"] == "SELECT COUNT(*) FROM customers"
    assert result["validated_sql"] == validated_sql
    assert result["query_result"] == query_result
    assert result["error"] is None
    search.assert_awaited_once()
    generate.assert_called_once()
    validate.assert_awaited_once()
    execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_repeated_graph_invocations_do_not_leak_state(monkeypatch):
    question_to_document = {
        "How many customers are there?": SchemaDocument(
            document_id="table_customers",
            category="table",
            title="Customers",
            content="Contains customer records.",
        ),
        "How many orders are there?": SchemaDocument(
            document_id="table_orders",
            category="table",
            title="Orders",
            content="Contains order records.",
        ),
    }
    question_to_sql = {
        "How many customers are there?": "SELECT COUNT(*) FROM customers",
        "How many orders are there?": "SELECT COUNT(*) FROM orders",
    }
    sql_to_validated_sql = {
        sql: f"{sql} LIMIT 100" for sql in question_to_sql.values()
    }
    search = AsyncMock(
        side_effect=lambda question, **kwargs: {
            "isError": False,
            "relevant_documents": [question_to_document[question]],
        }
    )
    generate = Mock(
        side_effect=lambda *, question, relevant_documents: question_to_sql[question]
    )
    validate = AsyncMock(
        side_effect=lambda *, sql, client: {
            "isError": False,
            "validated_sql": sql_to_validated_sql[sql],
        }
    )
    execute = AsyncMock(
        side_effect=lambda *, validated_sql, client, question: {
            "isError": False,
            "question": question,
            "sql": validated_sql,
        }
    )
    monkeypatch.setattr(nodes, "search_schema_tool_call", search)
    monkeypatch.setattr(nodes, "generate_sql", generate)
    monkeypatch.setattr(nodes, "validate_sql_tool_call", validate)
    monkeypatch.setattr(nodes, "execute_sql_tool_call", execute)
    graph = build_graph(object())

    customer_result = await graph.ainvoke(_initial_state())
    order_state = _initial_state()
    order_state["question"] = "How many orders are there?"
    order_result = await graph.ainvoke(order_state)

    assert customer_result["question"] == "How many customers are there?"
    assert customer_result["schema_documents"] == [
        question_to_document["How many customers are there?"]
    ]
    assert customer_result["generated_sql"] == question_to_sql[
        "How many customers are there?"
    ]
    assert customer_result["validated_sql"] == sql_to_validated_sql[
        question_to_sql["How many customers are there?"]
    ]

    assert order_result["question"] == "How many orders are there?"
    assert order_result["schema_documents"] == [
        question_to_document["How many orders are there?"]
    ]
    assert order_result["generated_sql"] == question_to_sql[
        "How many orders are there?"
    ]
    assert order_result["validated_sql"] == sql_to_validated_sql[
        question_to_sql["How many orders are there?"]
    ]
    assert search.await_count == 2
    assert generate.call_count == 2
    assert validate.await_count == 2
    assert execute.await_count == 2


@pytest.mark.asyncio
async def test_graph_stops_after_schema_retrieval_failure(monkeypatch):
    search = AsyncMock(
        return_value={"isError": True, "error": "Schema search unavailable"}
    )
    generate = Mock()
    validate = AsyncMock()
    execute = AsyncMock()
    monkeypatch.setattr(nodes, "search_schema_tool_call", search)
    monkeypatch.setattr(nodes, "generate_sql", generate)
    monkeypatch.setattr(nodes, "validate_sql_tool_call", validate)
    monkeypatch.setattr(nodes, "execute_sql_tool_call", execute)

    result = await build_graph(object()).ainvoke(_initial_state())

    assert result["error"] == {
        "stage": "schema_retrieval",
        "message": "Schema search unavailable",
        "retryable": False,
    }
    assert result["question"] == "How many customers are there?"
    generate.assert_not_called()
    validate.assert_not_awaited()
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_graph_stops_after_sql_generation_failure(monkeypatch):
    document = SchemaDocument(
        document_id="table_customers",
        category="table",
        title="Customers",
        content="Contains customer records.",
    )
    search = AsyncMock(
        return_value={"isError": False, "relevant_documents": [document]}
    )
    generate = Mock(side_effect=RuntimeError("SQL model unavailable"))
    validate = AsyncMock()
    execute = AsyncMock()
    monkeypatch.setattr(nodes, "search_schema_tool_call", search)
    monkeypatch.setattr(nodes, "generate_sql", generate)
    monkeypatch.setattr(nodes, "validate_sql_tool_call", validate)
    monkeypatch.setattr(nodes, "execute_sql_tool_call", execute)

    result = await build_graph(object()).ainvoke(_initial_state())

    assert result["error"] == {
        "stage": "sql_generation",
        "message": "SQL model unavailable",
        "retryable": False,
    }
    assert result["question"] == "How many customers are there?"
    assert result["generated_sql"] is None
    generate.assert_called_once()
    validate.assert_not_awaited()
    execute.assert_not_awaited()
