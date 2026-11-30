from functools import partial

from langgraph.graph import END, START, StateGraph
from sqlalchemy import Engine

from text_to_sql_agent.app.agent.graph.nodes import (
    retrieve_schema_node,
    generate_sql_node,
    validate_execute_sql_node,
    correct_sql_node
)
from text_to_sql_agent.app.agent.graph.state import TextToSQLState
from text_to_sql_agent.mcp_app.mcp_client_module import MCPClient
from typing import Callable

def route_on_error(state: TextToSQLState) -> str:
    """Route execution based on the presence of an error."""

    if state.get("error"):
        return END

    return "continue"

def route_after_validation(
    state: TextToSQLState,
) -> str:
    error = state.get("error")

    if (
        error
        and error.get("retryable")
        and state["retry_count"] < state["max_retries"]
    ):
        return "correct_sql"

    return "end"

def route_after_correction(
    state: TextToSQLState,
) -> str:
    if state.get("error"):
        return "end"

    return "validate_execute_sql"

def build_graph(client: MCPClient, *, engine: Engine | None = None,sql_generator: Callable = generate_sql_node,):
    """Build and compile the Text-to-SQL workflow."""

    graph = StateGraph(TextToSQLState)

    graph.add_node(
        "retrieve_schema",
        partial(retrieve_schema_node, client=client, engine=engine),
    )

    graph.add_node("generate_sql", sql_generator)

    graph.add_node(
        "validate_execute_sql",
        partial(validate_execute_sql_node, client=client),
    )

    graph.add_node(
        "correct_sql",
        partial(correct_sql_node, engine=engine),
    )

    # Initial edge
    graph.add_edge(START, "retrieve_schema")

    # Schema retrieval routing
    graph.add_conditional_edges(
        "retrieve_schema",
        route_on_error,
        {
            "continue": "generate_sql",
            END: END,
        },
    )

    # SQL generation routing
    graph.add_conditional_edges(
        "generate_sql",
        route_on_error,
        {
            "continue": "validate_execute_sql",
            END: END,
        },
    )

    # Validation and execution routing
    graph.add_conditional_edges(
        "validate_execute_sql",
        route_after_validation,
        {
            "correct_sql": "correct_sql",
            "end": END,
        },
    )

    # Correction routing
    graph.add_conditional_edges(
        "correct_sql",
        route_after_correction,
        {
            "validate_execute_sql": "validate_execute_sql",
            "end": END,
        },
    )

    return graph.compile()