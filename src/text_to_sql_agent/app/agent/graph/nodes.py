from typing import Any

from sqlalchemy import Engine

from text_to_sql_agent.app.agent.graph.state import TextToSQLState
from text_to_sql_agent.mcp_app.mcp_client_module import MCPClient
from text_to_sql_agent.app.services.search_schema_service import (
    search_schema_tool_call,
)
from text_to_sql_agent.app.services.validate_sql_service import (
    validate_sql_tool_call,
)
from text_to_sql_agent.app.services.generate_sql_service import (
    generate_sql,correct_sql
)
from text_to_sql_agent.app.services.execute_sql_service import (
    execute_sql_tool_call,
)

RETRYABLE_SQL_ERROR_CODES = frozenset({
    "sql_parse_error",
    "sql_syntax_error",
    "sql_schema_error",
})

def normalize_workflow_error(
    stage: str,
    error: Any,
) -> dict[str, Any]:
    """Normalize service errors into a consistent LangGraph error structure."""

    if isinstance(error, dict):
        code = error.get("code", "unknown_error")
        category = error.get("category", "unknown")
        message = error.get("message", "An unknown error occurred.")
    else:
        code = "unknown_error"
        category = "unknown"
        message = str(error)

    return {
        "stage": stage,
        "code": code,
        "category": category,
        "message": message,
        "retryable": code in RETRYABLE_SQL_ERROR_CODES,
    }

def _tool_error_message(error: Any) -> Any:
    if isinstance(error, dict):
        return error.get("message")
    return error


async def retrieve_schema_node(
    state: TextToSQLState,
    client: MCPClient,
    *,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Retrieve relevant schema documents for the user question."""

    result = await search_schema_tool_call(
        state["question"],
        client=client,
        engine=engine,
    )

    if result.get("isError"):
        return {
            "error": {
                "stage": "schema_retrieval",
                "message": result.get("error"),
                "retryable": False,
            }
        }

    return {
        "schema_documents": result["relevant_documents"],
        "error": None,
    }


def generate_sql_node(
    state: TextToSQLState,
) -> dict:
    """Generate SQL using the question and retrieved schema documents."""

    try:
        sql = generate_sql(
            question=state["question"],
            relevant_documents=state["schema_documents"],
        )

        return {
            "generated_sql": sql,
            "error": None,
        }

    except Exception as exc:
        return {
            "error": {
                "stage": "sql_generation",
                "message": str(exc),
                "retryable": False,
            }
        }



async def validate_execute_sql_node(
    state: TextToSQLState,
    client: MCPClient,
) -> dict[str, Any]:
    """Validate generated SQL and execute it if valid."""

    try:
        validation_result = await validate_sql_tool_call(
            sql=state["generated_sql"],
            client=client,
        )
    except Exception as exc:
        return {
            "error": normalize_workflow_error(
                "sql_validation",
                str(exc),
            )
        }

    if validation_result.get("isError"):
        return {
            "error": normalize_workflow_error(
                "sql_validation",
                validation_result.get("error"),
            )
        }

    validated_sql = validation_result["validated_sql"]

    try:
        execution_result = await execute_sql_tool_call(
            validated_sql=validated_sql,
            client=client,
            question=state["question"],
        )
    except Exception as exc:
        return {
            "validated_sql": validated_sql,
            "error": normalize_workflow_error(
                "sql_execution",
                str(exc),
            ),
        }

    if execution_result.get("isError"):
        return {
            "validated_sql": validated_sql,
            "error": normalize_workflow_error(
                "sql_execution",
                execution_result.get("error"),
            ),
        }

    return {
        "validated_sql": validated_sql,
        "query_result": execution_result,
        "error": None,
    }


def correct_sql_node(
    state: TextToSQLState,
    *,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Generate corrected SQL using the previous SQL and its error details."""

    previous_sql = state["generated_sql"]
    error = state["error"]

    try:
        corrected_sql = correct_sql(
            question=state["question"],
            previous_sql=previous_sql,
            error=error,
            relevant_documents=state["schema_documents"],
            engine=engine,
        )

        attempt = state["retry_count"] + 1

        history_entry = {
            "attempt": attempt,
            "previous_sql": previous_sql,
            "error": error,
            "corrected_sql": corrected_sql,
        }

        return {
            "generated_sql": corrected_sql,
            "validated_sql": None,
            "query_result": None,
            "error": None,
            "retry_count": attempt,
            "retry_history": [
                *state["retry_history"],
                history_entry,
            ],
        }

    except Exception as exc:
        return {
            "error": {
                "stage": "sql_correction",
                "code": "sql_correction_error",
                "category": "sql_generation",
                "message": str(exc),
                "retryable": False,
            }
        }