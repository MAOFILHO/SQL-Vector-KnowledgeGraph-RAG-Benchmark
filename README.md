# SQL, Vector and Knowledge Graph RAG Benchmark

**Which one answers which question?**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE) [![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](pyproject.toml) [![PostgreSQL 17 + pgvector](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)](docker-compose.yml) [![Neo4j 2026.11.0](https://img.shields.io/badge/Neo4j-2026.11.0-4581C3?logo=neo4j&logoColor=white)](docker-compose.yml) [![DuckDB 2.0.1](https://img.shields.io/badge/DuckDB-2.0.1-FFF000?logo=duckdb&logoColor=black)](pyproject.toml) [![Claude Haiku 5.5](https://img.shields.io/badge/LLM-Claude%20Haiku%205.5-D97757?logo=anthropic&logoColor=white)](config.yaml)

When an AI assistant answers questions about company data, should that data sit in **SQL tables**,
a **vector store** or a **knowledge graph**?

This project gives **4 setups** the **same facts, the same 140 questions and the same AI model**,
and measures which ones answer correctly, how fast, and at what cost.

> **Status: test run complete** (30 Dec 2026). See [Results](#results), or the full [REPORT.md](REPORT.md).

## The Answer

**In the six comparisons planned in advance, no clear difference was found between the two engines
compared.** For a decision, that means:

- **If you already use Postgres, this test gives no accuracy reason to add a graph database** for
  lookup, totals or multi-hop questions like these. It does not prove that a graph would never help.
- **Vector search alone looks like a poor fit for totals, multi-hop and text + links.** This is a
  description only: none of the planned comparisons tested it.
- **Speed can be a reason to choose a graph.** For long chains in dense networks, Neo4j was up to 4.4
  times faster than the fastest Postgres query we tested, and 13.8 times faster than our recursive one
  ([corrected on 31 Dec 2026](#correction-31-dec-2026)). For one or two steps, both took a few
  milliseconds or less.

## Setups Compared

| # | Setup | How it finds facts | Engine |
|---|-------|--------------------|--------|
| 1 | **SQL** (`sql`) | tables and word search | Postgres |
| 2 | **Vector** (`vector`) | search by meaning | Postgres with pgvector |
| 3 | **Graph** (`kg`) | nodes, links and word search | Neo4j |
| 4 | **Router** (`router`) | the AI first chooses one or more of the three | all three |

## Results

### Decision table

A question counts as solved when at least two of its three answers are correct.

| Question type | Planned comparison | Which one is better? | SQL solved | Vector solved | Graph solved | Router solved |
| --- | --- | --- | --- | --- | --- | --- |
| **lookup**: find one fact | SQL vs Graph | **no clear difference** | 20 of 20 | 20 of 20 | 20 of 20 | 20 of 20 |
| **totals**: count or rank | SQL vs Graph | **no clear difference** | 20 of 20 | 6 of 20 | 20 of 20 | 20 of 20 |
| **multi-hop**: find a chain of shared directors | Graph vs SQL | **no clear difference** | 38 of 40 | 10 of 40 | 40 of 40 | 40 of 40 |
| **meaning** (not reliable): say what a text says | Vector vs SQL | **no clear difference** (not reliable) | 17 of 20 | 18 of 20 | 18 of 20 | 17 of 20 |
| **text + links**: find linked companies whose text names a topic | Router vs Graph | **no clear difference** | 15 of 20 | 0 of 20 | 13 of 20 | 15 of 20 |
| **no-answer**: notice that the data does not say | Vector vs Graph | **no clear difference** | 19 of 20 | 20 of 20 | 19 of 20 | 19 of 20 |

"No clear difference" does not mean that two setups are the same. It means that this test cannot
tell them apart. The four "solved" columns are descriptions, not tested results.

![Questions solved by each setup, for each question type](results/report/solved.svg)

### Time and cost

| Measure | SQL | Vector | Graph | Router |
|---------|----:|-------:|------:|-------:|
| Time for one answer, median | 3.7 s | 5.4 s | 5.2 s | 5.7 s |
| AI cost of 1,000 answers | $1.37 | $2.48 | $1.50 | $1.63 |
| Time to load the data | 4 s | 265 s | 14 s | 284 s (all three) |
| Storage | 69 MB | 235 MB | 58 MB | 361 MB (all three) |

These are descriptions only. [REPORT.md](REPORT.md) has the intervals, the statistics, the speed
charts and the wrong answers.

### Speed

This is a separate test on generated networks of 20,000 nodes, without AI. The question: how many nodes
can be reached within some number of hops? Times are medians. The fastest in each row is **bold** (two,
if they are the same after rounding).

Postgres has two columns. *Recursive* is one SQL statement, which follows a node again each time a later
hop reaches it. *Traversal* is a function that keeps a table of visited nodes and follows only new ones.
DuckDB is a second SQL engine.

**100 links per node**

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.4 ms** | 0.5 ms | 23.3 ms | 1.5 ms |
| 2 | 3.5 ms | 4.0 ms | 26.9 ms | **2.5 ms** |
| 3 | 104 ms | 105 ms | 45.2 ms | **27.1 ms** |
| 4 | 380 ms | 270 ms | 89.0 ms | **68.0 ms** |
| 5 | 662 ms | 262 ms | 108 ms | **66.9 ms** |
| 6 | 946 ms | 302 ms | 171 ms | **68.7 ms** |

**10 links per node**

| Hops | Postgres recursive | Postgres traversal | DuckDB | Neo4j |
| --- | --- | --- | --- | --- |
| 1 | **0.4 ms** | 0.5 ms | 2.8 ms | 1.8 ms |
| 2 | **0.5 ms** | **0.5 ms** | 2.9 ms | 1.7 ms |
| 3 | **0.8 ms** | 0.9 ms | 2.9 ms | 2.4 ms |
| 4 | **3.0 ms** | 3.3 ms | 3.4 ms | 3.1 ms |
| 5 | 15.7 ms | 16.8 ms | **4.7 ms** | 6.9 ms |
| 6 | 52.7 ms | 43.3 ms | **9.9 ms** | 13.6 ms |

**Where Neo4j gets ahead of Postgres**, there and at every deeper hop count. "Fastest" is the faster of
the two Postgres styles at each hop count:

| Generated network | Neo4j is ahead of the fastest Postgres style from | Postgres style used there | Postgres vs Neo4j there | Neo4j is ahead of the recursive query from | Recursive vs Neo4j there |
| --- | --- | --- | --- | --- | --- |
| 20,000 nodes, 5 links each | 6 hops | recursive | 5.0 ms vs 3.8 ms | 6 hops | 5.0 ms vs 3.8 ms |
| 20,000 nodes, 10 links each | 5 hops | recursive | 15.7 ms vs 6.9 ms | 5 hops | 15.7 ms vs 6.9 ms |
| 20,000 nodes, 25 links each | 3 hops | recursive | 4.8 ms vs 3.2 ms | 3 hops | 4.8 ms vs 3.2 ms |
| 20,000 nodes, 50 links each | 3 hops | recursive | 21.8 ms vs 8.4 ms | 3 hops | 21.8 ms vs 8.4 ms |
| 20,000 nodes, 100 links each | 2 hops | recursive | 3.5 ms vs 2.5 ms | 2 hops | 3.5 ms vs 2.5 ms |
| 200,000 nodes, 10 links each | 4 hops | recursive | 4.1 ms vs 3.6 ms | 4 hops | 4.1 ms vs 3.6 ms |

Where two times are within about 1 ms, the gap is too small to matter.

#### Correction, 31 Dec 2026

This page said that Neo4j was about 14 times faster than Postgres. That was measured against the
recursive query, which does needless work: it follows nodes again that it has already reached. A third
run added the traversal, and the largest gap is now 4.4 times. The earlier runs are kept, and no accuracy
score changed. Thanks to Mohammad Sayem Uddin, who pointed this out in a comment on LinkedIn.

## Limits

- **One AI model** gave all the answers. Another model may give other results.
- **One dataset, from early 2022**: public filings of US companies. The answers are not current facts.
- **Few questions.** With 20 or 40 per type, only very large differences can pass the test.
- **The meaning scores are not reliable.** An AI judge gave them, and it agreed with a person on
  only 10 of 15 answers. Do not use them to choose anything.
- **The text + links scores of SQL and Graph are partly caused by our ready-made tools.** Without
  them, SQL solved 19 of 20 instead of 15, and Graph 18 instead of 13 (extra analysis, description only).
- **The speed test is separate.** It uses generated networks, one user and no AI, so it says nothing
  about accuracy.

Not tested: many users at once, cloud deployment, and building a graph from raw text with an LLM.

## Evaluation Framework

- **Questions:** 140 test questions of six types, written before any setup ran. Right answers come
  from separate code or from passages that the owner approved, never from an engine under test.
- **Same conditions:** every setup has the same facts, answer instructions and AI model, and at most 3
  tool calls per question.
- **Runs:** each question is asked 3 times per setup, which gives 1,680 answers. Another 360 answers
  test SQL and Graph without their ready-made tools.
- **Freeze:** setups were tuned on 28 other questions. Everything that can change a result was then
  frozen, and is checked against [freeze.json](freeze.json) before a paid test call.
- **Scoring:** code scores five types. An AI judge (Claude Sonnet 5.6) scores the meaning answers.
- **Statistics:** one planned comparison per question type, with an exact McNemar test (it
  compares two setups on the same questions) and the Holm correction (it allows for testing six things
  at once). Everything else is a description.

[SPEC.md](SPEC.md) has every rule and term.

## The Architecture

```mermaid
flowchart LR
    sec["SEC filings"] --> norm["Normalise<br/>(same facts, same text)"]
    norm --> pg[("Postgres<br/>tables + word search")]
    norm --> vec[("Postgres + pgvector<br/>embeddings")]
    norm --> neo[("Neo4j<br/>graph + word search")]
    pg --> arms["4 setups<br/>Claude Haiku 5.5"]
    vec --> arms
    neo --> arms
    q["Questions"] --> arms
    arms --> saved[("Saved answers<br/>results/")]
    saved -->|"meaning answers"| judge["AI judge<br/>Claude Sonnet 5.6"]
    judge --> verdicts[("Saved verdicts<br/>results/")]
    saved --> score["make score<br/>make report"]
    verdicts --> score
    gold["Right answers<br/>(separate code or owner)"] --> score
```

`make score` and `make report` use only what is saved, so they need no AI model and no database.

## 🛠️ Tech Stack

| Layer | Technology |
|-------|-----------|
| **Language** | Python 3.12, managed with `uv` |
| **SQL and vector** | PostgreSQL 17 with pgvector |
| **Graph** | Neo4j Community 2026.11.0 |
| **Second SQL engine (speed test only)** | DuckDB |
| **Embeddings** | `all-MiniLM-L6-v2`, run locally |
| **LLM** | Claude Haiku 5.5 for the answers, Claude Sonnet 5.6 as the judge |
| **Right answers for paths** | NetworkX |
| **Containers** | Docker Compose, each image fixed to one exact version |
| **Charts** | `matplotlib` |
| **Tests** | `pytest`, `mypy` in strict mode |

## Requirements

To get the tables again from the saved answers:

- **[uv](https://docs.astral.sh/uv/)**, `git` and `make`. uv installs Python 3.12 by itself.
- About 2 GB of disk space, for the Python packages and the dataset.
- **No API key, no Docker and no GPU.**

To run the engines too: **Docker** with Compose. On macOS, Colima with 8 GB of memory works.

### Pinned core dependencies

[uv.lock](uv.lock) pins the full set.

```
anthropic==2.25.0
duckdb==2.0.1
matplotlib==3.11.2
neo4j==6.4.1
networkx==3.7
numpy==2.6.0
pgvector==0.5.1
psycopg==3.3.11
sentence-transformers==6.3.0
```

## Reproduce the Tables

```bash
git clone https://github.com/MAOFILHO/SQL-Vector-KnowledgeGraph-RAG-Benchmark.git
cd SQL-Vector-KnowledgeGraph-RAG-Benchmark
make score
```

The first run installs the Python packages and downloads the dataset (about 670 MB) at a fixed
commit. It then scores the saved answers and prints the tables. It makes no AI calls.

`make report` writes [REPORT.md](REPORT.md) and its charts again, from the same saved answers.
`git diff REPORT.md` should then show no change.

## Usage

These commands are free. Where an AI model is needed, they use a pretend one.

```bash
make up            # start Postgres and Neo4j
make load          # load every engine and check the counts (about 5 minutes)
make ask           # one example question through the setups, with real database queries
make templates     # the ready-made tools: a director path between two companies
make rehearsal     # the whole test run, with a pretend AI and a pretend judge
make speed         # small speed comparison of Postgres, DuckDB and Neo4j (about a minute)
make down          # stop the databases and keep the data
```

`make load` also writes its own load times to `results/build_effort.json`, which the tables show.
`git restore results/build_effort.json` brings the published ones back.

### Repeat the paid runs

This calls the Claude API and costs real money. The published run cost:

| Part | Paid calls for | Cost |
|------|---------------|-----:|
| Test run | 1,680 answers | $2.93 |
| Extra test without the ready-made tools | 360 answers | $0.84 |
| Judge | 240 meaning answers | $0.65 |
| **Total** | | **$4.42** |

With tuning, the whole project cost $5.21. Prices are those of December 2026.

1. Put your key in a file named `.env`, which git ignores: `BENCH_ANTHROPIC_API_KEY=...`
2. Move the saved answers out of the repo. Otherwise the code sees answers that you did not pay for,
   and refuses to start.
3. Run the steps in this order:

```bash
mkdir ../published-results
mv results/attempts results/verdicts results/checks results/second-check ../published-results/

make up && make load
make estimate                                           # a rough guess, until real calls are paid
uv run python -m src.test_run main --paid --calls 10    # the first 10 calls, to see the real cost
uv run python -m src.test_run main --paid               # the rest
uv run python -m src.test_run extra --paid              # without the ready-made tools
uv run python -m src.test_run judge --paid --calls 10   # the first 10 calls of the AI judge
uv run python -m src.test_run judge --paid              # the rest
make second-check                                       # you score 15 answers yourself
make score
```

Do not run `make speed` at the same time, because each would distort the other's times.

Every answer is saved at once, so a stopped run continues where it was. New answers will differ a
little from the published ones.

`make report` also needs the saved answers of the last tuning round. Copy them back only when all paid
calls are done:

```bash
cp ../published-results/attempts/tuning-round-3.jsonl results/attempts/
cp ../published-results/verdicts/tuning-round-3.jsonl results/verdicts/
make report
```

It stops if its text no longer fits your numbers. `git restore results` brings the published results back.

## Configuration

Settings are in [config.yaml](config.yaml). Changing it breaks the freeze, so paid test calls then stop.

| Setting | Default | Description |
|---------|---------|-------------|
| `postgres.port` | `5434` | Postgres port, on this machine only |
| `neo4j.http_port` / `neo4j.bolt_port` | `7474` / `7687` | Neo4j ports, on this machine only |
| `llm.arm_model` | `claude-haiku-5-5` | The model that answers, the same for every setup |
| `llm.max_tool_calls` | `3` | Tool calls per question |
| `judge_model` | `claude-sonnet-5-6` | The model that scores meaning answers |
| `spending.max_spend_usd` | `10` | Paid calls stop at this total |

## Project Structure

```
SQL-Vector-KnowledgeGraph-RAG-Benchmark/
├── REPORT.md                 # the full report, written by `make report`
├── SPEC.md                   # question, rules, measures and statistics
├── questions/                # 140 test and 28 development questions, with right answers
├── results/
│   ├── attempts/             # every saved answer
│   ├── verdicts/             # what the AI judge decided
│   ├── second-check/         # the 15 scores of the owner
│   ├── speed/                # speed measurements
│   └── report/               # charts of the report
├── src/
│   ├── load/                 # download, normalise and load the dataset
│   ├── arms/                 # the four setups (sql.py, vector.py, kg.py, router.py)
│   ├── gold/                 # right answers, without any engine
│   ├── score/                # scoring, judge and statistics
│   ├── report/               # template, values and charts of REPORT.md
│   ├── speed/                # the speed test
│   ├── test_run.py           # the paid test run
│   └── spending.py           # the running total and the hard stop
├── tests/
├── .scratch/                 # the build tickets
├── freeze.json               # fingerprints of everything that can change a result
├── Makefile                  # every command
├── config.yaml
├── docker-compose.yml
└── LICENSE
```

## Tests

```bash
make test          # all tests. Needs Docker and `make load`, but no API key
make typecheck
```

The tests use pretend AI replies, so they cost nothing.

## Credits

- **Dataset:** [SEC-EDGAR-filings-dataset](https://github.com/fakabbir/SEC-EDGAR-filings-dataset) by
  Fakabbir Amin. The original filings come from [SEC EDGAR](https://www.sec.gov/edgar) and the
  [SEC Insider Transactions Data Sets](https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets).
  The dataset's README says that the raw SEC data is in the public domain. The dataset is downloaded,
  not copied into this repo. The questions and saved answers quote parts of the filings.
- **[GraphRAG-Benchmark](https://github.com/GraphRAG-Bench/GraphRAG-Benchmark)** (MIT): a reference
  for question levels and measures.
- **[vector-vs-graph-rag](https://github.com/CodeAlekh/vector-vs-graph-rag)**: its notes on what did
  not work are the reason that SQL and Graph get the same ready-made tools here. It has no licence file.
- **Mohammad Sayem Uddin**: the LinkedIn comment that led to the third speed run and its
  [correction](#correction-31-dec-2026).
- **Embedding model:** [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
  by Sentence Transformers.

No code was copied from these projects. The speed test is a rewrite of two scripts from an earlier,
unpublished speed test of Postgres, DuckDB and Kuzu.

## AI Assistance

The code and texts were written with Claude Code. The author set the question, and approved the
rules, the questions, the freeze and the spending.

## Author

**Marcos Oliveira** — [LinkedIn](https://www.linkedin.com/in/mfilho1/) | [GitHub](https://github.com/MAOFILHO)

## License

[MIT](LICENSE), for the code, questions and report of this project.
