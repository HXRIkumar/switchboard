.DEFAULT_GOAL := help
.PHONY: help install check test api web demo eval-live eval-replay eval-retrieval loadtest loop-up loop-chaos k8s-up k8s-load k8s-kill k8s-crash k8s-down

help: ## List the targets
	@grep -E '^[a-z0-9-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "%-16s %s\n", $$1, $$2}'

install: ## Install Python and web dependencies
	uv sync
	cd web && npm ci

check: ## Lint, format check and tests, as CI runs them
	uv run ruff check .
	uv run ruff format --check .
	uv run pytest
	cd web && npm run lint && npm run typecheck && npm test

test: ## Python tests only
	uv run pytest

api: ## API on port 8000. Set SWITCHBOARD_LLM_MODE=live in .env to use the real model
	uv run python -m switchboard.api

web: ## Operator UI on port 3000
	cd web && npm run dev

demo: ## Fill the inbox of a running API with example conversations
	uv run python scripts/demo.py

eval-live: ## Run the evaluation for real (needs a key, costs about a dollar)
	SWITCHBOARD_LLM_MODE=live uv run python -m switchboard.evals.run --split all --trials 3 --publish

eval-replay: ## Re-grade the recorded answers: no key, no cost
	SWITCHBOARD_LLM_MODE=replay uv run python -m switchboard.evals.run --split dev --min-success 0.85

eval-retrieval: ## Compare retrieval methods (uses recorded phrasings)
	SWITCHBOARD_LLM_MODE=replay uv run python -m switchboard.evals.retrieval

loadtest: ## Load test a running stub-mode API
	uv run locust -f loadtest/locustfile.py --headless --host http://127.0.0.1:8000 -u 40 -r 4 -t 60s --only-summary

loop-up: ## Start Kafka and PostgreSQL for the feedback loop
	docker compose -f docker-compose.loop.yml up -d --wait

loop-chaos: ## Kill the loop's workers at random and check that nothing is lost or counted twice
	uv run --extra loop python scripts/loop_chaos.py

k8s-up: ## Create a small Kubernetes cluster (k3d) and deploy everything to it
	deploy/k8s/up.sh

k8s-load: ## Load test the cluster with 1, 8, 32 and 64 users
	deploy/k8s/loadtest.sh load

k8s-kill: ## Delete and kill pods under load, then check the bill
	deploy/k8s/loadtest.sh kill --hard

k8s-crash: ## Kill model servers in the middle of their answers
	deploy/k8s/loadtest.sh crash

k8s-down: ## Delete the cluster
	k3d cluster delete switchboard
