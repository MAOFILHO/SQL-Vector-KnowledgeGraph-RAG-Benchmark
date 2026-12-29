.PHONY: up down load test typecheck

up: ## Start the databases and wait until they are ready
	uv run python -m src.containers up -d --wait

down: ## Stop the databases. The loaded data is kept
	uv run python -m src.containers down

load: ## Download the dataset if needed, load it and check the counts
	uv run python -m src.load

test: up ## Run all tests
	uv run pytest

typecheck:
	uv run mypy
