FROM ?= Lockheed Martin
TO ?= Cheniere Energy
HOPS ?= 1
FILES ?=

SHELL := /bin/bash

.PHONY: up down load questions ask router tune judge judge-check rehearsal score score-rehearsal report second-check practice templates estimate speed speed-sweep test typecheck

up: ## Start the databases and wait until they are ready
	uv run python -m src.containers up -d --wait

down: ## Stop the databases. The loaded data is kept
	uv run python -m src.containers down

load: ## Download the dataset if needed, load every engine and check the counts. Takes about 5 minutes
	uv run python -m src.load

questions: ## Write the questions and their gold answers from the source files. Uses no database and no LLM
	uv run python -m src.gold

ask: up ## Ask all arms one example question, with fake LLM responses and real database queries. Costs nothing
	uv run python -m src.ask

router: up ## Show the router arm combining links and text for one development question, with a fake LLM. Costs nothing
	uv run python -m src.ask --router

tune: up ## Score all arms on the development questions, with a pretend LLM. Costs nothing. src/tune.py has the paid way
	uv run python -m src.tune

judge: ## Judge pretend answers to the meaning questions with a pretend judge. Costs nothing. src/judge.py has the paid way
	uv run python -m src.judge

judge-check: ## Compare the pretend judge with the scores that you wrote in the sheet of `make judge`. Costs nothing
	uv run python -m src.judge --check

rehearsal: up ## Run the whole test run with a pretend LLM and judge, and score it. Costs nothing. Everything goes in rehearsal/
	uv run python -m src.rehearsal

score: ## Show the results of the test run, from the saved answers. No LLM. Downloads the dataset if needed. src/test_run.py has the paid test run
	uv run python -m src.score

score-rehearsal: ## Show the results of the last rehearsal again
	uv run python -m src.score --rehearsal

report: ## Write REPORT.md and its charts from the saved results. No LLM and no database
	uv run python -m src.report

second-check: ## Score 15 meaning answers yourself, after the test run and the judge. Without any AI
	uv run python -m src.second_check

practice: ## Try the second check on pretend answers. Needs `make rehearsal` first
	uv run python -m src.second_check --practice

templates: up ## Show the query templates of the sql and kg arms. Costs nothing. Try FROM="Ecolab" TO="Cigna" HOPS=2
	uv run python -m src.show_templates "$(FROM)" "$(TO)" $(HOPS)

estimate: ## Show the money spent, the money left and what the rest should cost. Makes no calls
	uv run python -m src.estimate

speed: up ## Compare the speed of Postgres, DuckDB and Neo4j on a small generated network. Takes about a minute
	uv run python -m src.speed

speed-sweep: up ## Compare the speed on all six large networks and draw the chart. Keep the computer plugged in
	uv run python -m src.speed --sweep

test: up ## Run all tests, three files at a time. The full output is kept in logs/. For some files: FILES="tests/test_arm.py"
	@mkdir -p logs
	@log=logs/test-$$(date +%Y-%m-%d-%H%M%S)-$$$$.log; set -o pipefail; \
		uv run pytest -n 3 --dist loadfile --durations=15 $(FILES) 2>&1 | tee $$log; \
		status=$$?; echo "Full output: $$log"; exit $$status

typecheck:
	uv run mypy
