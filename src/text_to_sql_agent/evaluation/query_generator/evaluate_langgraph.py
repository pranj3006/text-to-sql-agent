import asyncio
import json
import time
import sys
from decimal import Decimal
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from text_to_sql_agent.app.services.core_service import (
    dispose_query_database_engine,
    get_query_database_engine,
)

from text_to_sql_agent.app.services.query_service import (
    process_question,
)

from text_to_sql_agent.evaluation.query_generator.golden_cases import (
    GOLDEN_CASES,
)

from sqlalchemy import Engine
from text_to_sql_agent.mcp_app.mcp_client_module import MCPClient
from mcp import StdioServerParameters
# Import MCPClient from your existing MCP client module.
# from text_to_sql_agent.app.mcp.client import MCPClient
from text_to_sql_agent.app.services import core_service as core

OUTPUT_FILE = Path(__file__).with_name(
    "langgraph_results.json"
)

ORDER_SENSITIVE_CASES = {"Q02", "Q08", "Q10"}


def normalize(value: Any) -> tuple:
    if value is None:
        return ("null", None)

    if isinstance(value, bool):
        return ("boolean", value)

    if isinstance(value, (int, float, Decimal)):
        return ("number", Decimal(str(value)).normalize())

    if isinstance(value, datetime):
        if value.time().isoformat() == "00:00:00":
            return ("date", value.date().isoformat())
        return ("datetime", value.isoformat())

    if isinstance(value, date):
        return ("date", value.isoformat())

    return ("string", str(value))


def compare_results(
    expected_rows: list[dict],
    actual_rows: list[dict],
    expected_columns: list[str] | None = None,
    *,
    preserve_order: bool = False,
) -> dict:

    if expected_columns is None:
        expected_columns = (
            list(expected_rows[0].keys())
            if expected_rows
            else []
        )

    actual_columns = (
        list(actual_rows[0].keys())
        if actual_rows
        else []
    )

    missing_columns = [
        col for col in expected_columns
        if col not in actual_columns
    ]

    extra_columns = [
        col for col in actual_columns
        if col not in expected_columns
    ]

    if missing_columns:
        return {
            "result_match": False,
            "output_schema_match": False,
            "expected_columns": expected_columns,
            "actual_columns": actual_columns,
            "missing_columns": missing_columns,
            "extra_columns": extra_columns,
            "expected_rows": expected_rows,
            "actual_rows": actual_rows,
        }

    def signatures(rows):
        return [
            tuple(
                (col, normalize(row[col]))
                for col in expected_columns
            )
            for row in rows
        ]

    expected_signatures = signatures(expected_rows)
    actual_signatures = signatures(actual_rows)

    if not preserve_order:
        expected_signatures = sorted(expected_signatures)
        actual_signatures = sorted(actual_signatures)

    result_match = (
        expected_signatures == actual_signatures
    )

    return {
        "result_match": result_match,
        "output_schema_match": not extra_columns,
        "expected_columns": expected_columns,
        "actual_columns": actual_columns,
        "missing_columns": missing_columns,
        "extra_columns": extra_columns,
        "expected_rows": expected_rows,
        "actual_rows": actual_rows,
    }


def fetch_rows(sql: str, engine: Engine) -> list[dict]:
    """Execute reference SQL in a read-only transaction."""

    with engine.connect() as connection:
        with connection.begin():

            if engine.dialect.name == "postgresql":
                connection.execute(
                    text("SET TRANSACTION READ ONLY")
                )
                connection.execute(
                    text(
                        "SET LOCAL statement_timeout = '5000ms'"
                    )
                )

            result = connection.execute(text(sql))

            return [
                dict(row)
                for row in result.mappings()
            ]


def extract_actual_rows(
    query_result: dict[str, Any],
) -> list[dict]:
    """Convert execution result rows into comparable dictionaries."""

    rows = query_result["rows"]

    return [
        dict(row)
        for row in rows
    ]


async def evaluate(
    client,
    engine: Engine,
) -> dict:

    report = []

    for case in GOLDEN_CASES:

        case_id = case["id"]
        question = case["question"]
        expected_columns = case.get("expected_columns", [])

        entry = {
            "id": case_id,
            "question": question,
            "status": "ERROR",
            "expected_columns": expected_columns,
        }

        started = time.perf_counter()

        try:
            # Invoke the complete LangGraph workflow.
            result = await process_question(
                question=question,
                client=client,
                engine=engine,
            )

            # Measure workflow latency independently of
            # reference SQL execution and comparison.
            entry["latency_seconds"] = round(
                time.perf_counter() - started,
                3,
            )

            if not result.success:

                entry["error"] = (
                    result.error.model_dump()
                    if result.error
                    else "Workflow failed without error details"
                )

                entry["status"] = "ERROR"

            else:

                query_result = result.query_result

                if not query_result:
                    raise ValueError(
                        "Workflow succeeded but query_result is empty"
                    )

                if query_result.get("isError"):
                    raise ValueError(
                        f"Execution result contains an error: "
                        f"{query_result.get('error')}"
                    )

                actual_rows = extract_actual_rows(
                    query_result
                )

                # Execute trusted reference SQL.
                expected_rows = fetch_rows(
                    case["reference_sql"],
                    engine,
                )

                comparison = compare_results(
                    expected_rows=expected_rows,
                    actual_rows=actual_rows,
                    expected_columns=expected_columns,
                    preserve_order=(
                        case_id in ORDER_SENSITIVE_CASES
                    ),
                )

                entry.update(comparison)

                entry["status"] = (
                    "PASS"
                    if (
                        comparison["result_match"]
                        and comparison["output_schema_match"]
                    )
                    else "PASS_WITH_SCHEMA_MISMATCH"
                    if comparison["result_match"]
                    else "FAIL"
                )

            # Preserve SQL evidence even when a downstream
            # workflow stage fails.
            entry["generated_sql"] = result.generated_sql
            entry["validated_sql"] = result.validated_sql

            if result.error:
                entry["workflow_error"] = (
                    result.error.model_dump()
                )

        except Exception as exc:

            entry["error"] = (
                f"{type(exc).__name__}: {exc}"
            )

        # Record latency if workflow invocation itself raised.
        if "latency_seconds" not in entry:
            entry["latency_seconds"] = round(
                time.perf_counter() - started,
                3,
            )

        report.append(entry)

        print(
            f"{entry['status']:25} {case_id} "
            f"({entry['latency_seconds']}s) "
            f"{question}"
        )

        if "error" in entry:
            print(f"    Error: {entry['error']}")

    passed = sum(
        item["status"] == "PASS"
        for item in report
    )

    schema_mismatch = sum(
        item["status"] == "PASS_WITH_SCHEMA_MISMATCH"
        for item in report
    )

    failed = sum(
        item["status"] == "FAIL"
        for item in report
    )

    errors = sum(
        item["status"] == "ERROR"
        for item in report
    )

    summary = {
        "total": len(report),
        "passed": passed,
        "schema_mismatch": schema_mismatch,
        "failed": failed,
        "errors": errors,
        "accuracy": round(
            passed / len(report), 4
        ) if report else 0,
        "results": report,
    }

    OUTPUT_FILE.write_text(
        json.dumps(summary, indent=2, default=str),
        encoding="utf-8",
    )

    print("\n--- LangGraph evaluation summary ---")
    print(f"Total:            {len(report)}")
    print(f"Passed:           {passed}")
    print(f"Schema mismatch:  {schema_mismatch}")
    print(f"Failed:           {failed}")
    print(f"Errors:           {errors}")
    print(f"Accuracy:         {summary['accuracy']:.1%}")
    print(f"Report:           {OUTPUT_FILE}")

    return summary

async def main():

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "text_to_sql_agent.mcp_app.mcp_server",
        ],
    )

    try:
        engine = core.get_query_database_engine()

        async with MCPClient(server_params) as client:

            summary = await evaluate(
                client=client,
                engine=engine,
            )

            return summary

    finally:
        dispose_query_database_engine()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())