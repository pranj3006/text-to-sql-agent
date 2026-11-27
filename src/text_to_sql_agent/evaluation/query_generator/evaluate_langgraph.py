import asyncio
import json
import time
from pathlib import Path

from text_to_sql_agent.app.services.query_service import (
    process_question,
)
from text_to_sql_agent.evaluation.query_generator.golden_cases import (
    GOLDEN_CASES,
)

from text_to_sql_agent.evaluation.query_generator.run_baseline import (
    compare_results,
)

OUTPUT_FILE = Path(__file__).with_name(
    "langgraph_results.json"
)


async def main():
    report = []

    for case in GOLDEN_CASES:
        case_id = case["id"]
        started = time.perf_counter()

        expected_columns = case.get("expected_columns", [])

        entry = {
            "id": case_id,
            "question": case["question"],
            "status": "ERROR",
            "expected_columns": expected_columns,
        }

        try:
            result = await process_question(case["question"])

            if result.error:
                entry["error"] = {
                    "stage": result.error.stage,
                    "message": result.error.message,
                    "retryable": result.error.retryable,
                }

                entry["status"] = "ERROR"

            else:
                query_result = result.query_result

                actual_rows = query_result["rows"]

                expected_rows = case["expected_rows"]

                comparison = compare_results(
                    expected_rows,
                    actual_rows,
                    expected_columns,
                )

                entry.update(comparison)

                entry["status"] = (
                    "PASS"
                    if comparison["result_match"]
                    and comparison["output_schema_match"]
                    else "PASS_WITH_SCHEMA_MISMATCH"
                    if comparison["result_match"]
                    else "FAIL"
                )

            entry["generated_sql"] = result.generated_sql
            entry["validated_sql"] = result.validated_sql

        except Exception as exc:
            entry["error"] = (
                f"{type(exc).__name__}: {exc}"
            )

        entry["latency_seconds"] = round(
            time.perf_counter() - started,
            3,
        )

        report.append(entry)

        print(
            f"{entry['status']:25} {case_id} "
            f"({entry['latency_seconds']}s)"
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
            passed / len(report),
            4,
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


if __name__ == "__main__":
    asyncio.run(main())