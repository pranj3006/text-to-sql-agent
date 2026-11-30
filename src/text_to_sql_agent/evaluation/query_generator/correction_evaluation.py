
import asyncio
import json
import sys
import time

from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from mcp import StdioServerParameters
from sqlalchemy import text
from sqlalchemy.engine import Engine

from text_to_sql_agent.app.services.query_service import (
    process_question,
)
from text_to_sql_agent.app.services.core_service import (
    dispose_query_database_engine,
)
from text_to_sql_agent.app.services import core_service as core
from text_to_sql_agent.mcp_app.mcp_client_module import MCPClient
from text_to_sql_agent.evaluation.query_generator.correction_cases import (
    CORRECTION_CASES,
)


OUTPUT_FILE = Path(__file__).with_name(
    "correction_results.json"
)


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

    return {
        "result_match": (
            expected_signatures == actual_signatures
        ),
        "output_schema_match": not extra_columns,
        "expected_columns": expected_columns,
        "actual_columns": actual_columns,
        "missing_columns": missing_columns,
        "extra_columns": extra_columns,
        "expected_rows": expected_rows,
        "actual_rows": actual_rows,
    }


def fetch_rows(
    sql: str,
    engine: Engine,
) -> list[dict]:
    """Execute trusted reference SQL in a read-only transaction."""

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

    return [
        dict(row)
        for row in query_result["rows"]
    ]


def make_faulty_sql_generator(initial_sql: str):
    """
    Return a deterministic LangGraph SQL generation node.

    This replaces only initial SQL generation.
    Validation, execution, and correction remain unchanged.
    """

    def faulty_sql_generator(
        state: dict[str, Any],
    ) -> dict:

        return {
            "generated_sql": initial_sql,
            "error": None,
        }

    return faulty_sql_generator


def get_initial_error(
    retry_history: list[dict],
) -> dict | None:
    """Get the first validation/execution error that triggered correction."""

    if not retry_history:
        return None

    return retry_history[0].get("error")


async def evaluate(
    client: MCPClient,
    engine: Engine,
) -> dict:

    report = []

    for case in CORRECTION_CASES:

        case_id = case["id"]
        question = case["question"]
        initial_sql = case["initial_sql"]

        expected_columns = case.get(
            "expected_columns",
            [],
        )

        entry = {
            "id": case_id,
            "question": question,
            "initial_sql": initial_sql,
            "expected_initial_error_code": (
                case["expected_initial_error_code"]
            ),
            "status": "ERROR",
        }

        started = time.perf_counter()

        try:
            sql_generator = make_faulty_sql_generator(
                initial_sql
            )

            result = await process_question(
                question=question,
                client=client,
                engine=engine,
                sql_generator=sql_generator,
            )

            entry["latency_seconds"] = round(
                time.perf_counter() - started,
                3,
            )

            retry_history = result.retry_history
            retry_count = result.retry_count

            initial_error = get_initial_error(
                retry_history
            )

            actual_initial_error_code = (
                initial_error.get("code")
                if initial_error
                else None
            )

            initial_error_match = (
                actual_initial_error_code
                == case["expected_initial_error_code"]
            )

            entry.update({
                "initial_error": initial_error,
                "actual_initial_error_code": (
                    actual_initial_error_code
                ),
                "initial_error_match": (
                    initial_error_match
                ),
                "retry_count": retry_count,
                "retry_history": retry_history,
                "correction_attempted": retry_count > 0,
                "workflow_success": result.success,
                "generated_sql": result.generated_sql,
                "validated_sql": result.validated_sql,
            })

            if result.error:
                entry["workflow_error"] = (
                    result.error.model_dump()
                )

            if not result.success:
                entry["status"] = "CORRECTION_FAILED"

            elif retry_count == 0:
                entry["status"] = "CORRECTION_FAILED"

            elif not initial_error_match:
                entry["status"] = "FAIL"

            else:
                query_result = result.query_result

                if not query_result:
                    raise ValueError(
                        "Workflow succeeded but query_result is empty"
                    )

                if query_result.get("isError"):
                    raise ValueError(
                        "Execution result contains an error: "
                        f"{query_result.get('error')}"
                    )

                actual_rows = extract_actual_rows(
                    query_result
                )

                expected_rows = fetch_rows(
                    case["reference_sql"],
                    engine,
                )

                comparison = compare_results(
                    expected_rows=expected_rows,
                    actual_rows=actual_rows,
                    expected_columns=expected_columns,
                    preserve_order=case.get(
                        "preserve_order",
                        False,
                    ),
                )

                entry.update(comparison)

                entry["correction_execution_success"] = True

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

        except Exception as exc:
            entry["error"] = (
                f"{type(exc).__name__}: {exc}"
            )

            entry["status"] = "ERROR"

        if "latency_seconds" not in entry:
            entry["latency_seconds"] = round(
                time.perf_counter() - started,
                3,
            )

        report.append(entry)

        print(
            f"{entry['status']:30} "
            f"{case_id} "
            f"({entry['latency_seconds']}s) "
            f"{question}"
        )

        if entry.get("error"):
            print(f"    Error: {entry['error']}")

        if entry.get("workflow_error"):
            print(
                f"    Workflow error: "
                f"{entry['workflow_error']}"
            )

    passed = sum(
        item["status"] == "PASS"
        for item in report
    )

    schema_mismatch = sum(
        item["status"] == "PASS_WITH_SCHEMA_MISMATCH"
        for item in report
    )

    failed = sum(
        item["status"] in {
            "FAIL",
            "CORRECTION_FAILED",
        }
        for item in report
    )

    errors = sum(
        item["status"] == "ERROR"
        for item in report
    )

    correction_attempted = sum(
        item.get("correction_attempted", False)
        for item in report
    )

    summary = {
        "total": len(report),
        "passed": passed,
        "schema_mismatch": schema_mismatch,
        "failed": failed,
        "errors": errors,
        "correction_attempted": correction_attempted,
        "accuracy": round(
            passed / len(report), 4
        ) if report else 0,
        "results": report,
    }

    OUTPUT_FILE.write_text(
        json.dumps(
            summary,
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )

    print("\n--- SQL correction evaluation summary ---")
    print(f"Total:                 {len(report)}")
    print(f"Passed:                {passed}")
    print(f"Schema mismatch:       {schema_mismatch}")
    print(f"Failed:                {failed}")
    print(f"Errors:                {errors}")
    print(f"Correction attempted:  {correction_attempted}")
    print(f"Accuracy:              {summary['accuracy']:.1%}")
    print(f"Report:                {OUTPUT_FILE}")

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
            return await evaluate(
                client=client,
                engine=engine,
            )

    finally:
        dispose_query_database_engine()


if __name__ == "__main__":
    asyncio.run(main())
