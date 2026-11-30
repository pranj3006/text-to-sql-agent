from types import SimpleNamespace

from text_to_sql_agent.app.rag.schema_documents import SchemaDocument
from text_to_sql_agent.app.services import generate_sql_service


def test_generate_sql_strips_code_fence(monkeypatch):
    captured: dict[str, object] = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                output_text="```sql\nSELECT customer_name FROM customers\n```"
            )

    monkeypatch.setattr(
        generate_sql_service.core,
        "get_schema_context",
        lambda engine: SimpleNamespace(
            description="SQL dialect: sqlite\ncustomers(customer_name TEXT)",
        ),
    )
    monkeypatch.setattr(
        generate_sql_service.core,
        "_get_openai_client",
        lambda: SimpleNamespace(responses=FakeResponses()),
    )

    document = SchemaDocument(
        document_id="table_customers",
        category="table",
        title="Customers",
        content="Table: customers",
    )

    sql = generate_sql_service.generate_sql(
        "List customer names",
        [document],
        engine=SimpleNamespace(),
    )

    assert sql == "SELECT customer_name FROM customers"
    assert "Table: customers" in captured["input"]
    assert "List customer names" in captured["input"]


def test_generate_sql_uses_configured_engine_when_not_provided(monkeypatch):
    configured_engine = SimpleNamespace()
    received_engines = []

    class FakeResponses:
        def create(self, **kwargs):
            return SimpleNamespace(output_text="  SELECT 1  ")

    monkeypatch.setattr(
        generate_sql_service.core,
        "get_query_database_engine",
        lambda: configured_engine,
    )
    monkeypatch.setattr(
        generate_sql_service.core,
        "get_schema_context",
        lambda engine: (
            received_engines.append(engine)
            or SimpleNamespace(description="SQL dialect: sqlite")
        ),
    )
    monkeypatch.setattr(
        generate_sql_service.core,
        "prepare_relevant_documents_instructions",
        lambda documents: "None",
    )
    monkeypatch.setattr(
        generate_sql_service.core,
        "_get_openai_client",
        lambda: SimpleNamespace(responses=FakeResponses()),
    )

    sql = generate_sql_service.generate_sql("Count rows", [])

    assert sql == "SELECT 1"
    assert received_engines == [configured_engine]


def test_correct_sql_uses_error_feedback_and_strips_code_fence(monkeypatch):
    captured: dict[str, object] = {}

    class FakeResponses:
        def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                output_text="```sql\nSELECT customer_name FROM customers\n```"
            )

    monkeypatch.setattr(
        generate_sql_service.core,
        "get_schema_context",
        lambda engine: SimpleNamespace(
            description="SQL dialect: postgres\ncustomers(customer_name TEXT)",
        ),
    )
    monkeypatch.setattr(
        generate_sql_service.core,
        "prepare_relevant_documents_instructions",
        lambda documents: "Table: customers",
    )
    monkeypatch.setattr(
        generate_sql_service.core,
        "_get_openai_client",
        lambda: SimpleNamespace(responses=FakeResponses()),
    )

    document = SchemaDocument(
        document_id="table_customers",
        category="table",
        title="Customers",
        content="Table: customers",
    )
    error = {"message": "column customer_name does not exist"}

    sql = generate_sql_service.correct_sql(
        "List customer names",
        "SELECT name FROM customers",
        error,
        [document],
        engine=SimpleNamespace(),
    )

    assert sql == "SELECT customer_name FROM customers"
    assert "List customer names" in captured["input"]
    assert "SELECT name FROM customers" in captured["input"]
    assert error["message"] in captured["input"]
    assert "Table: customers" in captured["input"]
