from typing import Any, get_type_hints
from unittest.mock import AsyncMock

import pytest

from text_to_sql_agent.app.agent.graph.nodes import (
    generate_sql_node,
    retrieve_schema_node,
    validate_execute_sql_node,
)
from text_to_sql_agent.app.agent.graph.state import TextToSQLState
from text_to_sql_agent.app.rag.schema_documents import SchemaDocument


def _state_with_generated_sql(sql: str) -> TextToSQLState:
    return TextToSQLState(
        question="How many customers are there?",
        schema_documents=None,
        generated_sql=sql,
        validated_sql=None,
        query_result=None,
        error=None,
        response=None,
        retry_count=0,
        max_retries=2,
        retry_history=[],
    )


def test_text_to_sql_state_declares_pipeline_fields():
    assert get_type_hints(TextToSQLState) == {
        "question": str,
        "schema_documents": list[dict[str, Any]] | None,
        "generated_sql": str | None,
        "validated_sql": str | None,
        "query_result": dict[str, Any] | None,
        "error": dict[str, Any] | None,
        "response": dict[str, Any] | None,
        "retry_count": int | None,
        "max_retries": int | None,
        "retry_history": list[dict[str, Any]] | None,
    }


def test_text_to_sql_state_requires_all_declared_fields():
    assert TextToSQLState.__required_keys__ == frozenset(
        {
            "question",
            "schema_documents",
            "generated_sql",
            "validated_sql",
            "query_result",
            "error",
            "response",
            "retry_count",
            "max_retries",
            "retry_history",
        }
    )
    assert TextToSQLState.__optional_keys__ == frozenset()


def test_text_to_sql_state_can_represent_successful_query():
    state = TextToSQLState(
        question="How many customers are there?",
        schema_documents=[{"title": "Customers", "content": "Customer records"}],
        generated_sql="SELECT COUNT(*) FROM customers",
        validated_sql="SELECT COUNT(*) FROM customers",
        query_result={"columns": ["count"], "rows": [{"count": 105}], "row_count": 1},
        error=None,
        response={"answer": "105"},
        retry_count=0,
        max_retries=2,
        retry_history=[],
    )

    assert isinstance(state, dict)
    assert state["question"] == "How many customers are there?"
    assert state["query_result"]["rows"] == [{"count": 105}]


@pytest.mark.asyncio
async def test_retrieve_schema_node_returns_documents(monkeypatch):
    document = SchemaDocument(
        document_id="table_customers",
        category="table",
        title="Customers",
        content="Contains customer records.",
    )
    search = AsyncMock(
        return_value={
            "isError": False,
            "relevant_documents": [document],
        }
    )
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.search_schema_tool_call",
        search,
    )
    client = object()
    engine = object()

    result = await retrieve_schema_node(
        TextToSQLState(
            question="How many customers are there?",
            schema_documents=None,
            generated_sql=None,
            validated_sql=None,
            query_result=None,
            error=None,
            response=None,
            retry_count=0,
            max_retries=2,
            retry_history=[],
        ),
        client,
        engine=engine,
    )

    assert result == {
        "schema_documents": [document],
        "error": None,
    }
    search.assert_awaited_once_with(
        "How many customers are there?",
        client=client,
        engine=engine,
    )


@pytest.mark.asyncio
async def test_retrieve_schema_node_returns_structured_failure(monkeypatch):
    search = AsyncMock(
        return_value={
            "isError": True,
            "error": "Schema search unavailable",
        }
    )
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.search_schema_tool_call",
        search,
    )

    result = await retrieve_schema_node(
        TextToSQLState(
            question="List customers",
            schema_documents=None,
            generated_sql=None,
            validated_sql=None,
            query_result=None,
            error=None,
            response=None,
            retry_count=0,
            max_retries=2,
            retry_history=[],
        ),
        object(),
    )

    assert result == {
        "error": {
            "stage": "schema_retrieval",
            "message": "Schema search unavailable",
            "retryable": False,
        }
    }


def test_generate_sql_node_returns_generated_sql(monkeypatch):
    document = SchemaDocument(
        document_id="table_customers",
        category="table",
        title="Customers",
        content="Contains customer records.",
    )
    captured: dict[str, object] = {}

    def fake_generate_sql(*, question, relevant_documents):
        captured["question"] = question
        captured["relevant_documents"] = relevant_documents
        return "SELECT COUNT(*) AS customer_count FROM customers"

    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.generate_sql",
        fake_generate_sql,
    )

    result = generate_sql_node(
        TextToSQLState(
            question="How many customers are there?",
            schema_documents=[document],
            generated_sql=None,
            validated_sql=None,
            query_result=None,
            error=None,
            response=None,
            retry_count=0,
            max_retries=2,
            retry_history=[],
        )
    )

    assert result == {
        "generated_sql": "SELECT COUNT(*) AS customer_count FROM customers",
        "error": None,
    }
    assert captured == {
        "question": "How many customers are there?",
        "relevant_documents": [document],
    }


def test_generate_sql_node_returns_structured_failure(monkeypatch):
    def fake_generate_sql(*, question, relevant_documents):
        raise RuntimeError("SQL model unavailable")

    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.generate_sql",
        fake_generate_sql,
    )

    result = generate_sql_node(
        TextToSQLState(
            question="List customers",
            schema_documents=[],
            generated_sql=None,
            validated_sql=None,
            query_result=None,
            error=None,
            response=None,
            retry_count=0,
            max_retries=2,
            retry_history=[],
        )
    )

    assert result == {
        "error": {
            "stage": "sql_generation",
            "message": "SQL model unavailable",
            "retryable": False,
        }
    }


def test_generate_sql_node_retains_empty_sql_response(monkeypatch):
    def fake_generate_sql(*, question, relevant_documents):
        return ""

    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.generate_sql",
        fake_generate_sql,
    )

    result = generate_sql_node(
        TextToSQLState(
            question="List customers",
            schema_documents=[],
            generated_sql=None,
            validated_sql=None,
            query_result=None,
            error=None,
            response=None,
            retry_count=0,
            max_retries=2,
            retry_history=[],
        )
    )

    assert result == {
        "generated_sql": "",
        "error": None,
    }


@pytest.mark.asyncio
async def test_validate_execute_sql_node_validates_and_executes(monkeypatch):
    validated_sql = "SELECT COUNT(*) FROM public.customers LIMIT 100"
    execution_result = {
        "isError": False,
        "columns": ["count"],
        "rows": [{"count": 12}],
        "row_count": 1,
    }
    validate = AsyncMock(
        return_value={"isError": False, "validated_sql": validated_sql}
    )
    execute = AsyncMock(return_value=execution_result)
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.validate_sql_tool_call",
        validate,
    )
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.execute_sql_tool_call",
        execute,
    )
    client = object()

    result = await validate_execute_sql_node(
        _state_with_generated_sql("SELECT COUNT(*) FROM customers"),
        client,
    )

    assert result == {
        "validated_sql": validated_sql,
        "query_result": execution_result,
        "error": None,
    }
    validate.assert_awaited_once_with(
        sql="SELECT COUNT(*) FROM customers",
        client=client,
    )
    execute.assert_awaited_once_with(
        validated_sql=validated_sql,
        client=client,
        question="How many customers are there?",
    )


@pytest.mark.asyncio
async def test_validate_execute_sql_node_skips_execution_when_validation_fails(
    monkeypatch,
):
    validate = AsyncMock(
        return_value={
            "isError": True,
            "error": {
                "code": "sql_policy_error",
                "category": "sql_policy",
                "message": "SQL is not allowed",
            },
        }
    )
    execute = AsyncMock()
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.validate_sql_tool_call",
        validate,
    )
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.execute_sql_tool_call",
        execute,
    )

    result = await validate_execute_sql_node(
        _state_with_generated_sql("DELETE FROM customers"),
        object(),
    )

    assert result == {
        "error": {
            "stage": "sql_validation",
            "code": "sql_policy_error",
            "category": "sql_policy",
            "message": "SQL is not allowed",
            "retryable": False,
        }
    }
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_validate_execute_sql_node_retains_validated_sql_on_execution_failure(
    monkeypatch,
):
    validated_sql = "SELECT * FROM public.customers LIMIT 100"
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.validate_sql_tool_call",
        AsyncMock(
            return_value={"isError": False, "validated_sql": validated_sql}
        ),
    )
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.execute_sql_tool_call",
        AsyncMock(
            return_value={
                "isError": True,
                "error": {
                    "code": "database_connection_error",
                    "category": "infrastructure",
                    "message": "Database unavailable",
                },
            }
        ),
    )

    result = await validate_execute_sql_node(
        _state_with_generated_sql("SELECT * FROM customers"),
        object(),
    )

    assert result == {
        "validated_sql": validated_sql,
        "error": {
            "stage": "sql_execution",
            "code": "database_connection_error",
            "category": "infrastructure",
            "message": "Database unavailable",
            "retryable": False,
        },
    }


@pytest.mark.asyncio
async def test_validate_execute_sql_node_structures_validation_exception(
    monkeypatch,
):
    validate = AsyncMock(side_effect=RuntimeError("Validator unavailable"))
    execute = AsyncMock()
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.validate_sql_tool_call",
        validate,
    )
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.execute_sql_tool_call",
        execute,
    )

    result = await validate_execute_sql_node(
        _state_with_generated_sql("SELECT * FROM customers"),
        object(),
    )

    assert result == {
        "error": {
            "stage": "sql_validation",
            "code": "unknown_error",
            "category": "unknown",
            "message": "Validator unavailable",
            "retryable": False,
        }
    }
    execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_validate_execute_sql_node_structures_execution_exception(
    monkeypatch,
):
    validated_sql = "SELECT * FROM public.customers LIMIT 100"
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.validate_sql_tool_call",
        AsyncMock(
            return_value={"isError": False, "validated_sql": validated_sql}
        ),
    )
    monkeypatch.setattr(
        "text_to_sql_agent.app.agent.graph.nodes.execute_sql_tool_call",
        AsyncMock(side_effect=RuntimeError("Executor unavailable")),
    )

    result = await validate_execute_sql_node(
        _state_with_generated_sql("SELECT * FROM customers"),
        object(),
    )

    assert result == {
        "validated_sql": validated_sql,
        "error": {
            "stage": "sql_execution",
            "code": "unknown_error",
            "category": "unknown",
            "message": "Executor unavailable",
            "retryable": False,
        },
    }

