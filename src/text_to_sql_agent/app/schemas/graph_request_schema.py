from typing import Annotated,Any
from pydantic import BaseModel, Field


class TextToSQLRequest(BaseModel):
    question: str = Field(
        min_length=1,
        description="Natural language business question",
    )


class WorkflowError(BaseModel):
    stage: str
    message: str
    retryable: bool = False


class TextToSQLResponse(BaseModel):
    success: bool
    question: str

    generated_sql: str | None = None
    validated_sql: str | None = None

    query_result: dict[str, Any] | None = None

    error: WorkflowError | None = None

    retry_count: int = 0
    retry_history: list[dict[str, Any]] = Field(default_factory=list)