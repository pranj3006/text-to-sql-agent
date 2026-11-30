from typing import Any, TypedDict


class TextToSQLState(TypedDict):
    question: str

    schema_documents: list[dict[str, Any]] | None

    generated_sql: str | None
    validated_sql: str | None

    query_result: dict[str, Any] | None

    error: dict[str, Any] | None

    response: dict[str, Any] | None

    retry_count: int | None
    max_retries: int | None
    retry_history: list[dict[str, Any]] | None