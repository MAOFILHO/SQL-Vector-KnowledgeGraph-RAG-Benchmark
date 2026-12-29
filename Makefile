.PHONY: up down load speed test typecheck

up: ## Start the databases and wait until they are ready
	uv run python -m src.containers up -d --wait

down: ## Stop the databases. The loaded data is kept
	uv run python -m src.containers down

load: ## Download the dataset if needed, load every engine and check the counts. Takes about 5 minutes
	uv run python -m src.load

speed: up ## Compare the speed of Postgres, DuckDB and Neo4j on a small generated network. Takes about a minute
	uv run python -m src.speed

test: up ## Run all tests. Test files run side by side, three at a time
	uv run pytest -n 3 --dist loadfile

typecheck:
	uv run mypy
