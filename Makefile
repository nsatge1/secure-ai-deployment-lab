# Entry point for every task in the lab. Run `make` or `make help` to list targets.

.DEFAULT_GOAL := help
.PHONY: help env hooks scan-secrets check-env lock models ingest ask up down ps logs db-shell clean

help: ## List available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  %-14s %s\n", $$1, $$2}'

env: ## Create .env from .env.example (never overwrites) and restrict its permissions
	@if [ -f .env ]; then \
		echo ".env already exists, left untouched"; \
	else \
		cp .env.example .env && echo ".env created: replace every CHANGE_ME value"; \
	fi
	@chmod 600 .env

hooks: ## Install the git pre-commit hooks (requires pre-commit)
	pre-commit install

scan-secrets: ## Scan the whole git history for secrets (requires gitleaks)
	gitleaks git --redact --verbose .

check-env: ## Refuse to start if .env is missing or still has placeholders
	@test -f .env || { echo "Missing .env: run 'make env' first"; exit 1; }
	@if grep -q CHANGE_ME .env; then \
		echo "Replace every CHANGE_ME value in .env before starting"; exit 1; \
	fi

lock: ## Pin API dependencies with exact versions and hashes (requires uv)
	cd api && uv pip compile requirements.in --universal --python-version 3.13 \
		--generate-hashes --output-file requirements.txt

models: check-env ## Download the models (the only step with Internet access)
	docker compose --profile tools run --rm --build models-pull

ingest: check-env ## Chunk, embed and store the documents of data/fake-docs (rag_ingest role)
	docker compose --profile tools run --rm --build ingest

ask: ## Ask a question from inside the API container, until Nginx exists: make ask Q="..."
	@docker compose exec api python -c "import json, sys, urllib.request as u; \
		r = u.urlopen(u.Request('http://127.0.0.1:8000/ask', data=json.dumps({'question': sys.argv[1]}).encode(), \
		headers={'Content-Type': 'application/json'}), timeout=600); \
		print(json.dumps(json.load(r), indent=2, ensure_ascii=False))" "$(Q)"

up: check-env ## Build if needed, start the stack and wait until services are healthy
	docker compose up -d --build --wait

down: ## Stop the stack (data volumes are kept)
	docker compose down

ps: ## Show services and their health
	docker compose ps

logs: ## Follow the logs of all services
	docker compose logs -f

db-shell: ## Open a psql shell as the admin, inside the db container
	docker compose exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

clean: ## Stop the stack AND delete its volumes (all data is lost)
	docker compose down -v
