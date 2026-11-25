# Project State — Agentic Text-to-SQL

**Audited:** 2026-11-16

**Overall status:** Prototype. The baseline workflow, schema-document corpus, retrieval benchmark components, MCP server, and FastAPI MCP client/endpoints are present. Fresh database bootstrap, end-to-end query verification, and database-backed MCP behavior remain unverified.

**Current focus:** Validate the local application/database split, make startup and the retail schema seed reproducible, then rerun the baseline and retrieval evaluations before claiming phase completion.

## Local database assignments

- `app_db` is the FastAPI application's database, configured by `DATABASE_URL`. It stores `schema_documents` and other application-owned data.
- `business_db` is the Text-to-SQL analytics target, configured by `TEXT_TO_SQL_DATABASE_URL`. It stores the retail business tables and seed data; generated SQL and query-generator reference SQL run against this database.
- Compose provisions separate application and analytics login roles. The retail schema/data setup and the read-only business grants still require the documented manual bootstrap and have not been verified against a fresh PostgreSQL data directory.

## Objective

Translate natural-language retail analytics questions into safe SQL, execute against controlled PostgreSQL data, verify results, and return an evidence-backed answer with SQL and execution metadata.

## Current implementation

| Area | Implemented | Tested | Verified / limits |
|---|---|---|---|
| Retail database and ground truth | Retail schema, seed SQL, and reference query definitions exist under `src/text_to_sql_agent/db_scripts/` and `evaluation/query_generator/`. | No fresh-database bootstrap test is recorded in the checked-in suite. | Compose creates separated `app_db` and `business_db`, but the retail bootstrap is still a manual step and not yet proven against a fresh cluster. |
| Baseline Text-to-SQL | FastAPI `/query`, dynamic schema reflection, model-backed SQL generation, SQLGlot validation, read-only execution, and row limiting are implemented in `app/text_to_sql.py`. | Unit tests exist for configuration and retrieval helpers; no end-to-end live query test is recorded. | The flow is implemented but not verified end to end against a live database and model. |
| Query-generator evaluation | Reference and model-backed evaluation runners exist in `evaluation/query_generator/`. | Not freshly run in this audit. | The active golden-case module assigns `GOLDEN_CASES` twice, and the later assignment overrides the earlier list. |
| Schema document corpus | 11 curated table, relationship, and business-rule documents exist, and Alembic manages `schema_documents` in `app_db`. | Schema-document and migration-related unit tests exist. | Fresh migration/indexing and live permissions have not been verified. |
| Schema retrieval | PostgreSQL FTS, OpenAI embedding generation, pgvector vector retrieval, and hybrid FTS/vector retrieval with RRF are implemented under `app/rag/`. | Unit tests cover RRF, hybrid behavior, retrieval metrics, and benchmark case integrity. | These are standalone experimental components; the SQL-generation flow does not currently call them. |
| Retrieval evaluation | Three evaluators share 15 cases (R01–R15) and report Recall@3/5/10, Precision@5, MRR@10, nDCG@5, and latency. | Benchmark definitions and metrics are covered by unit tests. | Evaluators print to stdout and do not persist a benchmark report. The live benchmark was not rerun in this audit. |
| MCP server and FastAPI client | Server registers `health_check`, `search_schema`, `validate_sql_tool`, and `execute_readonly_sql`; FastAPI owns one lifespan-scoped client and exposes `/mcp/tools` and `/mcp/schema-search`. | 34 API/MCP tests pass: lifecycle and endpoint tests with a fake client, MCP tool/client unit tests, and a stdio smoke test against the real server. | API tests verify startup, app-state dependency use, shared client reuse, structured schema-search results, shutdown, and startup failure. The stdio test verifies tool discovery, health checks, and SQL validation only; database-backed behavior and authorization remain unverified. The validator uses a hard-coded PostgreSQL/public object allowlist; execution separately reflects and validates against the configured analytics database. |
| LangGraph | Compiled workflow for schema retrieval, SQL generation, validation, and execution. | Graph tests cover error routing, repeated invocation isolation, original-question retention on failures, SQL retention on success, and early termination after upstream failures using mocked service boundaries. | Graph orchestration is not connected to the API and has not been verified against a live model or database. |
| Hardening | Auth/RBAC, cache, Celery, and telemetry scaffolding exists. | Not verified as a complete runtime path. | No production readiness or security claim is supported. |

## Recent code changes reviewed

- The MCP implementation is under `src/text_to_sql_agent/mcp_app/`. FastAPI starts one MCP client in its lifespan, makes it available through `app.state.mcp_client`, and exposes `/mcp/tools` and `/mcp/schema-search`. The client closes and the database engines are disposed on shutdown; a client-startup error fails application startup.
- The LangGraph workflow is built by `app/agent/graph/graph.py`; `build_graph` binds the MCP client to the retrieval and validation/execution nodes. Focused tests cover graph routing, repeated invocations, state retention, and upstream-failure short-circuiting with service calls mocked, not live model or database behavior. The graph is not connected to the FastAPI `/query` route.
- MCP client/API lifecycle and endpoint tests are under `src/text_to_sql_agent/tests/api/`. They use a fake client and do not exercise database-backed schema retrieval. The MCP server remains independently runnable and its tools do not form an integrated `/query` agent workflow. The SQL execution tool reuses the existing Text-to-SQL execution path; the validator has its own fixed table/schema allowlist.
- The retrieval benchmark in `src/text_to_sql_agent/evaluation/rag/retrieval_cases.py` defines 15 cases and uses the same corpus as the RAG/document retrieval components.
- Hybrid retrieval with Reciprocal Rank Fusion and focused tests are implemented under `src/text_to_sql_agent/app/rag/`, `src/text_to_sql_agent/evaluation/rag/`, and `src/text_to_sql_agent/tests/rag/`.

## Retrieval benchmark and current decision

The repository contains a 15-case retrieval benchmark, but no fresh raw benchmark report is checked in and it was not rerun during this audit. The supplied benchmark summary in the existing documentation is therefore treated as a reported result, not verified evidence.

At the code level, the current retrieval stack favors FTS as the simplest baseline for the curated 11-document corpus, while vector and hybrid recall/precision metrics remain experimental and are not wired into the SQL-generation flow. A live benchmark should be rerun with a known database state, embedding model, and exact output before using those numbers for product decisions.

## Verification evidence

The following focused verification was run on 2026-11-16:

- `DATABASE_URL='postgresql+asyncpg://localhost/app_db' TEXT_TO_SQL_DATABASE_URL='postgresql+psycopg://localhost/business_db' OPENAI_API_KEY='' LOG_DIR=/tmp OTEL_ENABLED=false uv run --no-sync pytest -q src/text_to_sql_agent/tests/api src/text_to_sql_agent/tests/mcp` — **34 passed** in 5.42s, with one dependency deprecation warning. The API tests mock the MCP client and database initialization; the stdio test covers tool discovery, health checks, and SQL validation. Database-backed tools were not called.
- `git diff --check` — passed.

Additional focused verification on 2026-11-20:

- `DATABASE_URL='postgresql+asyncpg://localhost/app_db' TEXT_TO_SQL_DATABASE_URL='postgresql+psycopg://localhost/business_db' OPENAI_API_KEY='' LOG_DIR=/tmp OTEL_ENABLED=false uv run --no-sync pytest -q src/text_to_sql_agent/tests/test_agent_graph.py src/text_to_sql_agent/tests/test_agent_state.py` — **19 passed**. Graph calls to schema retrieval, SQL generation, validation, and execution were mocked; no live model or database was used.

Additional graph state-isolation verification on 2026-11-24:

- `DATABASE_URL='postgresql+asyncpg://localhost/app_db' TEXT_TO_SQL_DATABASE_URL='postgresql+psycopg://localhost/business_db' OPENAI_API_KEY='' LOG_DIR=/tmp OTEL_ENABLED=false uv run --no-sync pytest -q src/text_to_sql_agent/tests/test_agent_graph.py src/text_to_sql_agent/tests/test_agent_state.py` — **20 passed**. The suite includes repeated invocations with different questions, state retention assertions, and checks that upstream failures skip downstream services.

These are unit/API and protocol results only; they do not establish live database or end-to-end Text-to-SQL behavior.

Previous audit results, including the 2026-11-13 MCP-only command and the 2026-11-12 retrieval tests, are historical and are not represented as rerun in this update.

The following results were recorded in the 2026-11-12 audit and were not rerun here:

- `DATABASE_URL='postgresql+asyncpg://app_user:unused@localhost/app_db' TEXT_TO_SQL_DATABASE_URL='postgresql+psycopg://business_reader:unused@localhost/business_db' OPENAI_API_KEY='' uv run --no-sync pytest -q src/text_to_sql_agent/tests/mcp` — **14 passed** in 2.89s. These are unit tests; retrieval/database and execution dependencies are mocked.
- `DATABASE_URL='postgresql+asyncpg://app_user:secret@127.0.0.1/app_db' TEXT_TO_SQL_DATABASE_URL='sqlite:///unused.db' OPENAI_API_KEY='' uv run --no-sync pytest -q src/text_to_sql_agent/tests/rag/test_hybrid_retriever.py src/text_to_sql_agent/tests/rag/test_rrf.py src/text_to_sql_agent/tests/rag/test_retrieval_cases.py src/text_to_sql_agent/tests/rag/test_metrics.py` — **34 passed** in 2.15s.
- `git diff --check` — **passed** before this documentation update; rerun after changes.

## Known gaps and next task

- Confirm the intended retrieval benchmark input: the case model defines `retrieval_query`, but the evaluators currently pass `question` instead.
- Reconcile the duplicate `GOLDEN_CASES` assignment in `evaluation/query_generator/golden_cases.py` before using query-generator metrics as evidence.
- Verify Compose creates `app_db`/`app_user` and `business_db`/`business_reader` on a fresh PostgreSQL cluster, then make the retail schema/seed workflow reproducible and test the grants.
- Re-run the FTS/vector/hybrid evaluation with the same 15 cases and record the database/doc state, exact commands, and raw output in a durable report.
- Resolve the MCP validation tool's fixed `public` schema/table list versus runtime-reflected query database objects; then exercise all tools through a real MCP client against configured databases and define authorization before exposing the server beyond trusted local use.
- Verify the baseline with a live database and model only after the database and security controls are reproducible; keep MCP separate from the `/query` agent workflow until its integration scope is explicit.

See [ROADMAP.md](ROADMAP.md) for phase status, [ARCHITECTURE.md](ARCHITECTURE.md) for observed wiring, and [DECISIONS.md](DECISIONS.md) for recorded decisions.
