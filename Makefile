# Entry point for every task in the lab. Run `make` or `make help` to list targets.

.DEFAULT_GOAL := help
.PHONY: help env hooks scan-secrets check-env certs lock models ingest ask up down ps logs db-shell clean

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

certs: ## Create a self-signed TLS certificate for localhost in nginx/certs (never overwrites)
	@if [ -f nginx/certs/cert.pem ]; then \
		echo "nginx/certs/cert.pem already exists, left untouched"; \
	else \
		mkdir -p nginx/certs && \
		openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
			-subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
			-keyout nginx/certs/key.pem -out nginx/certs/cert.pem && \
		chmod 600 nginx/certs/key.pem && \
		echo "Certificate created in nginx/certs (valid 365 days)"; \
	fi

lock: ## Pin API dependencies with exact versions and hashes (requires uv)
	cd api && uv pip compile requirements.in --universal --python-version 3.13 \
		--generate-hashes --output-file requirements.txt

models: check-env ## Download the models (the only step with Internet access)
	docker compose --profile tools run --rm --build models-pull

ingest: check-env ## Chunk, embed and store the documents of data/fake-docs (rag_ingest role)
	docker compose --profile tools run --rm --build ingest

ask: check-env ## Ask a question through Nginx (HTTPS + API key): make ask Q="..."
	@API_KEY="$$(sed -n 's/^API_KEY=//p' .env)"; \
	printf 'X-API-Key: %s\n' "$$API_KEY" | curl --silent --show-error --max-time 600 \
		--cacert nginx/certs/cert.pem -H @- -H 'Content-Type: application/json' \
		--data "$$(python3 -c 'import json, sys; print(json.dumps({"question": sys.argv[1]}))' "$(Q)")" \
		--write-out '\nHTTP %{http_code}\n' https://localhost/ask

up: check-env certs ## Build if needed, start the stack and wait until services are healthy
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
