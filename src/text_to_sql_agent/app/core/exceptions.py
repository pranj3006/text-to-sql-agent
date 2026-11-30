"""Domain exceptions + FastAPI exception handlers, registered once in main.py."""
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

from text_to_sql_agent.app.core.logging import get_logger
from text_to_sql_agent.app.core.rbac import PermissionDenied
from sqlalchemy.exc import SQLAlchemyError

logger = get_logger(__name__)


class NotFoundError(Exception):
    def __init__(self, entity: str, identifier: str):
        self.entity, self.identifier = entity, identifier
        super().__init__(f"{entity} '{identifier}' not found")


class ConflictError(Exception):
    pass


class ExternalServiceError(Exception):
    """Raised when a downstream call (Azure OpenAI, MCP server, etc.) fails."""


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(NotFoundError)
    async def _not_found(request: Request, exc: NotFoundError):
        return JSONResponse(status.HTTP_404_NOT_FOUND, {"detail": str(exc)})

    @app.exception_handler(ConflictError)
    async def _conflict(request: Request, exc: ConflictError):
        return JSONResponse(status.HTTP_409_CONFLICT, {"detail": str(exc)})

    @app.exception_handler(PermissionDenied)
    async def _forbidden(request: Request, exc: PermissionDenied):
        return JSONResponse(status.HTTP_403_FORBIDDEN, {"detail": str(exc) or "Permission denied"})

    @app.exception_handler(ExternalServiceError)
    async def _bad_gateway(request: Request, exc: ExternalServiceError):
        logger.error("external_service_error", extra={"error": str(exc)})
        return JSONResponse(status.HTTP_502_BAD_GATEWAY, {"detail": "Upstream service error"})

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        logger.exception("unhandled_exception")
        return JSONResponse(
            status.HTTP_500_INTERNAL_SERVER_ERROR, {"detail": "Internal server error"}
        )


class SQLValidationError(ValueError):
    """Base exception for SQL validation failures."""


class SQLParseError(SQLValidationError):
    """Raised when SQL parsing fails."""


class SQLSchemaError(SQLValidationError):
    """Raised when SQL references an unavailable table or view."""


class SQLPolicyError(SQLValidationError):
    """Raised when SQL violates read-only or query safety policies."""


class SQLAuthorizationError(SQLValidationError):
    """Raised when SQL references an unauthorized schema or database."""

def get_validation_error_code(exc: ValueError) -> str:
    if isinstance(exc, SQLParseError):
        return "sql_parse_error"

    if isinstance(exc, SQLSchemaError):
        return "sql_schema_error"

    if isinstance(exc, SQLAuthorizationError):
        return "sql_authorization_error"

    if isinstance(exc, SQLPolicyError):
        return "sql_policy_error"

    return "sql_validation_error"


def extract_sqlstate(exc: SQLAlchemyError) -> str | None:
    """Extract PostgreSQL SQLSTATE from the underlying DBAPI exception."""
    original_error = getattr(exc, "orig", None)

    return (
        getattr(original_error, "sqlstate", None)
        or getattr(original_error, "pgcode", None)
    )


def classify_sqlstate(sqlstate: str | None) -> tuple[str, str]:
    """Map SQLSTATE to a stable error code and category."""

    if sqlstate == "42601":
        return "sql_syntax_error", "sql_syntax"

    if sqlstate in {"42703", "42P01", "42883"}:
        return "sql_schema_error", "sql_schema"

    if sqlstate == "57014":
        return "query_cancelled", "database"

    if sqlstate == "42501":
        return "permission_denied", "authorization"

    if sqlstate and sqlstate.startswith("08"):
        return "database_connection_error", "infrastructure"

    return "database_execution_error", "database"