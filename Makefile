.DEFAULT_GOAL := help

UV ?= uv
COMPOSE ?= docker compose
PYTEST_ARGS ?=

PACKAGE := text_to_sql_agent
SOURCE_DIR := src/text_to_sql_agent
TEST_DIR := $(SOURCE_DIR)/tests

.PHONY: help install db-up db-status db-logs db-down migrate index-schema \
	index-embeddings dev mcp mcp-dev graph test test-fast eval-golden \
	eval-baseline eval-baseline-v2 eval-langgraph eval-fts eval-vector \
	eval-hybrid embeddings-smoke

help: ## Show available commands
	@awk 'BEGIN { FS = ":.*##" } /^[a-zA-Z0-9_-]+:.*##/ { printf "  %-22s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

install: ## Install locked project dependencies
	$(UV) sync --locked

db-up: ## Start the local PostgreSQL service
	$(COMPOSE) up -d postgres

db-status: ## Show local Compose service status
	$(COMPOSE) ps

db-logs: ## Follow PostgreSQL logs
	$(COMPOSE) logs -f postgres

db-down: ## Stop and remove local Compose containers (database files are preserved)
	$(COMPOSE) down

migrate: ## Apply Alembic migrations to the application database
	$(UV) run --no-sync alembic -c $(SOURCE_DIR)/alembic.ini upgrade head

index-schema: ## Add or update curated schema documents
	$(UV) run --no-sync python -m $(PACKAGE).scripts.index_schema

index-embeddings: ## Generate and index schema-document embeddings (uses the embedding API)
	$(UV) run --no-sync python -m $(PACKAGE).scripts.index_schema_embeddings

dev: ## Run the FastAPI app with reload enabled
	$(UV) run --no-sync uvicorn $(PACKAGE).app.main:app --reload

mcp: ## Run the standalone MCP server over stdio
	$(UV) run --no-sync python -m $(PACKAGE).mcp_app.mcp_server

mcp-dev: ## Launch the MCP Inspector for the standalone server
	cd $(SOURCE_DIR) && $(UV) run --no-sync mcp dev mcp_app/mcp_server.py

graph: ## Run the sample LangGraph workflow
	$(UV) run --no-sync python -m $(PACKAGE).scripts.run_agent_graph

test: ## Run the complete pytest suite (includes live database-dependent tests)
	$(UV) run --no-sync pytest -q $(TEST_DIR) $(PYTEST_ARGS)

test-fast: ## Run tests without the PostgreSQL-backed retrieval test
	DATABASE_URL='postgresql+asyncpg://user:pass@127.0.0.1/app_db' \
	TEXT_TO_SQL_DATABASE_URL='sqlite:///unused.db' OPENAI_API_KEY='' \
	$(UV) run --no-sync pytest -q --ignore=$(TEST_DIR)/rag/test_retriever.py $(PYTEST_ARGS)

eval-golden: ## Refresh expected query results from the reference SQL
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.query_generator.run_golden

eval-baseline: ## Run the model-backed baseline evaluation (uses the chat API)
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.query_generator.run_baseline

eval-baseline-v2: ## Run the experimental retrieval-backed baseline evaluation
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.query_generator.run_baseline_v2

eval-langgraph: ## Run the LangGraph query evaluation (uses configured model/database)
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.query_generator.evaluate_langgraph

eval-fts: ## Run full-text retrieval evaluation against schema_documents
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.rag.evaluate_fts_retrieval

eval-vector: ## Run vector retrieval evaluation (uses the embedding API)
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.rag.evaluate_vector_retrieval

eval-hybrid: ## Run hybrid retrieval evaluation (uses the embedding API)
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.rag.evaluate_hybrid_retrieval

embeddings-smoke: ## Smoke-test the configured embedding API
	$(UV) run --no-sync python -m $(PACKAGE).scripts.test_run_embeddings

eval-correction: ## Run the LangGraph Correcton query evaluation (uses configured model/database)
	$(UV) run --no-sync python -m $(PACKAGE).evaluation.query_generator.correction_evaluation
