from functools import partial

from langgraph.graph import END, START, StateGraph
from sqlalchemy import Engine

from text_to_sql_agent.app.agent.graph.nodes import (
    retrieve_schema_node,
    generate_sql_node,
    validate_execute_sql_node,
)
from text_to_sql_agent.app.agent.graph.state import TextToSQLState
from text_to_sql_agent.mcp_app.mcp_client_module import MCPClient


def route_on_error(state: TextToSQLState) -> str:
    """Route execution based on the presence of an error."""

    if state.get("error"):
        return END

    return "continue"


def build_graph(client: MCPClient, *, engine: Engine | None = None):
    """Build and compile the Text-to-SQL workflow."""

    graph = StateGraph(TextToSQLState)

    graph.add_node(
        "retrieve_schema",
        partial(retrieve_schema_node, client=client, engine=engine),
    )
    graph.add_node("generate_sql", generate_sql_node)
    graph.add_node(
        "validate_execute_sql",
        partial(validate_execute_sql_node, client=client),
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

    # Final processing node
    graph.add_edge("validate_execute_sql", END    )

    return graph.compile()