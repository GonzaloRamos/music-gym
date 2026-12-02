.DEFAULT_GOAL := help

COMPOSE := docker compose
OLLAMA_MODEL ?= qwen2.5:1.5b
PYTHON ?= python3

.PHONY: help up up-ollama down logs seed test test-engine test-backend test-frontend test-qa ollama-pull secret-scan pdf

help: ## Show available Music Gym targets
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

up: ## Build and start the hardened Stage 0 stack (Postgres, API, Worker, Caddy on :8080)
	@test -f .env || (cp .env.example .env && echo "[make up] Created .env from .env.example")
	$(COMPOSE) up --build -d

up-ollama: ## Build and start Stage 0 stack with containerized Ollama on internal network
	@test -f .env || (cp .env.example .env && echo "[make up-ollama] Created .env from .env.example")
	OLLAMA_BASE_URL=http://ollama:11434 $(COMPOSE) --profile ollama up --build -d

down: ## Stop and remove the Stage 0 stack containers
	$(COMPOSE) down

logs: ## Tail logs from all running Stage 0 stack services
	$(COMPOSE) logs -f --tail=100

seed: ## Apply DB schema/migrations and load deterministic demo personas & 8-routine catalog
	@if $(COMPOSE) ps --status running --services 2>/dev/null | grep -qx api; then \
		$(COMPOSE) exec -T api python -m app.db.seed; \
	elif [ -d backend ]; then \
		cd backend && $(PYTHON) -m app.db.seed; \
	else \
		echo "[make seed] backend/ not present yet." && exit 1; \
	fi

test: test-engine test-backend test-frontend secret-scan ## Run unit/integration suites and secret scan

test-engine: ## Run canonical deterministic music/MEI engine tests
	@if [ -d engine ]; then \
		cd engine && pytest -q; \
	else \
		echo "[test-engine] engine/ not present yet." && exit 1; \
	fi

test-backend: ## Run FastAPI, RLS isolation, AI router & worker tests
	@if [ -d backend ]; then \
		cd backend && pytest -q; \
	else \
		echo "[test-backend] backend/ not present yet." && exit 1; \
	fi

test-frontend: ## Run frontend Vitest unit & TS engine parity tests
	@if [ -d frontend ]; then \
		cd frontend && npm test -- --run; \
	else \
		echo "[test-frontend] frontend/ not present yet." && exit 1; \
	fi

test-qa: ## Run end-to-end Playwright, security & acceptance QA suite
	@if [ -d tests ]; then \
		if [ -f tests/package.json ]; then \
			cd tests && npm test; \
		else \
			pytest -q tests; \
		fi; \
	else \
		echo "[test-qa] tests/ not present yet." && exit 1; \
	fi

ollama-pull: ## Pull and verify the default low-resource Ollama SLM (default: qwen2.5:1.5b)
	ollama pull $(OLLAMA_MODEL)
	ollama list | grep -F "$(OLLAMA_MODEL)"

secret-scan: ## Scan tracked files and frontend bundle for leaked secrets or .env files
	./infra/scripts/secret_scan.sh

pdf: ## Build Entrega 2 PDF documentation from entrega2/
	@if [ -f entrega2/build_pdf.sh ]; then \
		bash entrega2/build_pdf.sh; \
	elif [ -f entrega2/Makefile ]; then \
		$(MAKE) -C entrega2 pdf; \
	else \
		echo "[make pdf] entrega2/ build script not present yet." && exit 1; \
	fi
