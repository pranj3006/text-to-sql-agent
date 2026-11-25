# Development Roadmap

Progress is updated only when supported by repository and test evidence. Statuses below reflect the repository audit on 2026-11-16; they are not claims of successful end-to-end behavior.

## Audited status summary

| Phase | Status | Evidence-based summary |
|---|---|---|
| 01 — Database and ground truth | PARTIAL / NOT VERIFIED | Compose creates separate `app_db` and `business_db`; the retail schema/seed SQL are not automatically executed. Alembic manages `schema_documents` in `app_db`, not retail tables in `business_db`. No fresh-database test or verified database run was found. |
| 02 — Baseline Text-to-SQL | PROTOTYPE / NOT END-TO-END TESTED | FastAPI route, reflected target schema, dialect-aware generation, SQLGlot validation, and a separate query-database connection exist. The query path was not run end to end. |
| 03 — Evaluation harness | PARTIAL / NOT RUN | Runners and golden data exist. The imported case list is only five cases due to a second assignment overriding the earlier list. No fresh baseline report was produced. |
| 04 — Schema RAG | IMPLEMENTED COMPONENTS; EVALUATION REPORTED, NOT REPRODUCED | Curated documents, FTS, OpenAI embeddings, pgvector retrieval, hybrid RRF, and a 15-case benchmark are present. Supplied benchmark figures favor FTS on the current corpus, but no raw report is checked in and results were not reproduced in this audit. Retrieval is not integrated into SQL generation. |
| 05 — MCP server/tools | IMPLEMENTED; DATABASE INTEGRATION NOT VERIFIED | Server registers health, schema search, SQL validation, and read-only execution tools. FastAPI starts one lifespan-scoped MCP client and exposes tool-list and schema-search endpoints. API lifecycle/endpoint tests and standalone client/server tests pass; database behavior and authorization remain unverified. |
| 06 — LangGraph workflow | PROTOTYPE / NOT INTEGRATED | A compiled three-node graph and unit/integration tests cover success and early-stop routing with mocked service boundaries. The graph is not connected to the API; no live model/database run or baseline accuracy comparison is recorded. |
| 07 — Context and token optimization | NOT STARTED | No measurement or implementation found. |
| 08 — Hardening | SCAFFOLDING ONLY | Auth/RBAC, cache, Celery, and telemetry code exists, but integration and operational behavior are not verified. Compose now provisions a `business_reader` login, but local SQL grants and runtime behavior are not verified and a complete SQL object/column policy is not established. |

The current execution priority is Phase 01, followed by reliable Phase 02/03 verification. Early Phase 04/08 code does not satisfy those phase exit criteria and is not a reason to advance the roadmap.

## Phase 01 — Database and ground truth
**Current status:** PARTIAL / NOT VERIFIED

**Goal:** Reliable synthetic retail data and independently verified expected results.

Work:
- Define and validate schema, relationships, constraints, and business semantics.
- Make database initialization and seeding reproducible.
- Define revenue/order metrics and date semantics.
- Keep reference SQL and expected outputs independent of model output.

Exit criteria:
- Fresh database can be created from documented steps, including schema and seed data.
- Seed process is repeatable and expected counts are checked.
- Constraints and relationships are validated.
- Ground-truth queries return reproducible results.

## Phase 02 — Baseline Text-to-SQL
**Current status:** PROTOTYPE / NOT END-TO-END TESTED

**Goal:** A working baseline without retrieval or agent orchestration.

Work:
- Accept natural-language questions with bounded input.
- Supply bounded schema context.
- Generate structured SQL.
- Validate generated SQL deterministically.
- Execute with restricted credentials and resource limits.
- Return rows, SQL, and controlled errors.

Exit criteria:
- End-to-end baseline works for the supported question set.
- Safety controls are deterministic and tested.
- Failures are captured and understandable.

## Phase 03 — Evaluation harness
**Current status:** PARTIAL / NOT RUN AGAINST A LIVE DATABASE

**Goal:** Measure quality before adding advanced capabilities.

Work:
- Keep a stable, complete set of golden questions and expected results.
- Compare result sets with explicit ordering, duplicate, NULL, numeric, date, and alias rules.
- Track SQL validity, execution, result accuracy, answer correctness, security, latency, and token usage separately.
- Fix the duplicate golden-case assignment and honor per-case ordering/tolerance.

Exit criteria:
- Repeatable evaluation against a reproducibly initialized database.
- Fresh baseline report and regression suite.
- Known failures categorized with actual outputs.

## Phase 04 — Schema RAG
**Current status:** RETRIEVAL COMPONENTS IMPLEMENTED; REPORTED METRICS NOT REPRODUCED; NOT INTEGRATED

**Goal:** Improve relevant schema/business-context retrieval.

Work:
- Maintain the 11 traceable schema/business documents.
- Keep document and embedding indexing repeatable; verify database permissions and migration setup.
- Re-run the 15-case FTS/vector/hybrid comparison and preserve its raw output, configuration, and database state.
- Keep FTS as the preferred baseline only for the current corpus unless a reproducible benchmark changes the trade-off.
- Integrate retrieved context into SQL generation only after Phases 01–03 have reliable exit evidence; evaluate downstream SQL/result accuracy against the same baseline set.

Exit criteria:
- Repeatable document/embedding ingestion and live retrieval integration tests.
- Reproducible retrieval report for all strategies.
- Downstream comparison against the stable baseline showing measured impact before claiming RAG improves query quality.

## Phase 05 — MCP server/tools
**Current status:** SERVER AND FASTAPI CLIENT INTEGRATION IMPLEMENTED; DATABASE INTEGRATION NOT VERIFIED

The server registers `health_check`, `search_schema`, `validate_sql_tool`, and `execute_readonly_sql`. FastAPI starts one client in its lifespan, publishes it at `app.state.mcp_client`, and uses it for `/mcp/tools` and `/mcp/schema-search`; startup errors fail the application startup and shutdown closes the client. Lifecycle and endpoint tests use a fake MCP client. The standalone MCP suite also includes a real stdio client/server smoke test for discovery, health checks, and SQL validation. None of these tests exercises database-backed tools. Schema search uses the application database; execution reuses the analytics query path. The validation tool currently has a hard-coded PostgreSQL `public` table allowlist, which is not dynamically tied to the configured analytics schema.

The MCP client is not connected to the `/query` agent workflow. Before external use or declaring database integration complete, reconcile the validator's allowlist with target configuration, verify through configured databases, and define authentication/authorization and operational limits.

## Phase 06 — LangGraph workflow
**Current status:** PROTOTYPE / NOT INTEGRATED

The compiled graph sequences schema retrieval, SQL generation, and validation/execution, stopping after schema retrieval or SQL generation errors. Focused integration tests exercise the graph routing with mocked service boundaries. The graph is not connected to the API, and live model/database behavior and baseline accuracy have not been verified.

Before advancing this phase, bound retries, steps, tool calls, time, and state size; integrate only with explicit scope; and compare accuracy with the baseline.

## Phase 07 — Context and token optimization
**Current status:** NOT STARTED

Measure token budgets, latency, and cost before reducing context. Do not trade away accuracy without measured evidence.

## Phase 08 — Hardening
**Current status:** SCAFFOLDING ONLY

Complete and test authentication/authorization, SQL security/resource governance, prompt-injection defenses, observability, regression/load testing, and operational documentation. Existing scaffold code is not phase completion.

## Phase advancement rule

Do not advance solely because code or dependencies have been added. Review exit criteria and record evidence in `PROJECT_STATE.md`.
