
from typing import Any,Callable
from sqlalchemy import Engine
from text_to_sql_agent.mcp_app.mcp_client_module import MCPClient
from text_to_sql_agent.app.services.validate_sql_service import validate_sql_tool_call
from text_to_sql_agent.app.services.search_schema_service import search_schema_tool_call
from text_to_sql_agent.app.services.execute_sql_service import execute_sql_tool_call
from text_to_sql_agent.app.services.generate_sql_service import generate_sql
from text_to_sql_agent.app.services import core_service as core
from text_to_sql_agent.app.agent.graph.graph import build_graph
from text_to_sql_agent.app.agent.graph.nodes import generate_sql_node
from text_to_sql_agent.app.schemas.graph_request_schema import TextToSQLRequest, TextToSQLResponse, WorkflowError

async def answer_query(
    question: str,
    client: MCPClient,
    *,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Retrieve context, validate generated SQL, execute it, and return evidence.

    MCP transport and tool-level failures are converted into the same stable
    error response shape so callers do not need to inspect provider details.
    """
    query_engine = engine or core.get_query_database_engine()

    search_schema_result = await search_schema_tool_call(
        question,
        limit=5,
        client=client,
        engine=query_engine,
    )

    if search_schema_result["isError"]:        
        return search_schema_result
    schema_results = search_schema_result

    relevant_documents = search_schema_result["relevant_documents"]

    sql = generate_sql(question, relevant_documents, engine=query_engine)

    validated_sql_result = await validate_sql_tool_call(sql, client=client)

    if validated_sql_result["isError"]:        
        return validated_sql_result

    validated_sql = validated_sql_result["validated_sql"]

    execution_result = await execute_sql_tool_call(
        validated_sql,
        client=client,
        question=question,
    )
    
    if execution_result["isError"]:
        return execution_result    
    return execution_result



async def process_question(question: str,
    client: MCPClient,
    *,
    engine: Engine | None = None,
    sql_generator: Callable = generate_sql_node) -> TextToSQLResponse:

    text_to_sql_graph = build_graph(client, engine=engine,sql_generator=sql_generator)
    initial_state = {
        "question": question,
        "schema_documents": None,
        "generated_sql": None,
        "validated_sql": None,
        "query_result": None,
        "error": None,
        "response": None,
        "retry_count": 0,
        "max_retries": 2,
        "retry_history": [],
    }
    result = await text_to_sql_graph.ainvoke(initial_state)
    error_data = result.get("error")

    error = (
        WorkflowError(**error_data)
        if error_data
        else None
    )

    return TextToSQLResponse(
        success=error is None,
        question=result["question"],
        generated_sql=result.get("generated_sql"),
        validated_sql=result.get("validated_sql"),
        query_result=result.get("query_result"),
        error=error,
        retry_count=result.get("retry_count", 0),
        retry_history=result.get("retry_history", []),
    )