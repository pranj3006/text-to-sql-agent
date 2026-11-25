import asyncio
import sys

from mcp import StdioServerParameters

from text_to_sql_agent.app.agent.graph.graph import build_graph
from text_to_sql_agent.app.agent.graph.state import TextToSQLState
from text_to_sql_agent.mcp_app.mcp_client_module import MCPClient


async def main() -> None:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "text_to_sql_agent.mcp_app.mcp_server"],
    )

    initial_state = TextToSQLState(
        question="What is net revenue by product category?",
        schema_documents=None,
        generated_sql=None,
        validated_sql=None,
        query_result=None,
        error=None,
        response=None,
    )

    async with MCPClient(server_params) as client:
        text_to_sql_graph = build_graph(client)
        result = await text_to_sql_graph.ainvoke(initial_state)
        print(result)


if __name__ == "__main__":
    asyncio.run(main())
