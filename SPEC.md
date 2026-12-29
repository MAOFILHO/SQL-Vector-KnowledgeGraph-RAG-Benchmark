# SPEC: SQL vs vector vs knowledge graph on one dataset

Status: ready to build. Owner: Marcos Oliveira. Date: 2026-12-28.

## 1. Question this project answers

For a given type of question, which engine gives the correct answer, how fast, and at what token cost?

Existing repos test SQL vs graph, or vector vs graph. We found no strong repo that tests all three on the same data. This project does that.

**Final output:** a decision table that says "for this question type, use this engine", backed by results that anyone can re-run.

### Success criteria

1. All engines receive the same facts, the same questions and the same LLM.
2. No database engine produces the answer key.
3. One command re-runs the scoring from saved answers, with no LLM calls.
4. The report shows uncertainty. It never claims a winner that the statistics do not support.

A result such as "SQL wins almost everywhere" is a valid outcome. Do not tune the graph until it wins.

### Out of scope

- Web frontend, cloud deployment, user accounts
- Extracting a graph from raw text with an LLM (the links in this dataset are already structured)
- Load tests with many concurrent users

## 2. Terms

| Term | Meaning |
|---|---|
| Arm | One competing setup: `sql`, `vector`, `kg` or `router` |
| Company | An SEC filer, identified by `cik` (never by name) |
| Insider | A person or firm in a Form 3, 4 or 5, identified by `owner_cik` |
| Board hop | Two companies share at least one director. One board hop = two graph links: company → director → company |
| Gold answer | The correct answer, computed by independent Python code or checked by a human |
| Abstain | The arm says "not in the data" |

## 3. Dataset

Source: `github.com/fakabbir/SEC-EDGAR-filings-dataset`, commit `4f25f3c8307d642a3801a7ce2b5a5a2f6fc8c772`.
Its README says that the raw SEC data is public domain. The repo has no separate licence file, so download it at setup and do not commit a copy.

It fits because one source holds tables, text and links. Counts below were measured from the files.

| Layer | File in `data/staging/` | Size |
|---|---|---|
| Companies | `companies.jsonl` | 3,554 |
| Filings | `filings.jsonl` | 5,732 |
| Insider links | `owner_edges.jsonl` | 76,260 rows; 37,704 insiders; 5,161 companies |
| 10-K text | `sections.jsonl` | 409 sections, 115 companies, about 16.9M characters |
| Subsidiaries | `subsidiaries.jsonl` | 3,815 rows, 74 parent companies |

**It supports multi-hop questions.** 1,817 directors sit on two or more boards. The largest group joined by shared directors has 1,193 companies. Lockheed Martin reaches 3 companies at 1 board hop, 16 more at 2, and 52 more at 3.

### Data traps

| Trap | Rule |
|---|---|
| `sections.jsonl` has no company ID | Join through `filings.jsonl` on `accession_number` |
| `subsidiaries.jurisdiction` sometimes holds a company name | Do not ask questions about jurisdiction |
| `auditors.jsonl` has 20 rows | Do not use it |
| 81 insider rows have a blank name | Keep the row. Match on `owner_cik`. Do not ask about these insiders by name |
| 22 full names belong to more than one ID | Use some of these on purpose in lookup questions |
| Amended forms (`3/A`, `4/A`, `5/A`) repeat facts | Count distinct insiders or companies, not rows |
| Company names vary or are blank for the same ID | Use one name per `cik`: from `companies.jsonl` first, then the latest non-blank name in `owner_edges.jsonl` |
| Only 15 companies have both 10-K text and a place in the large director network | This limits "text + links" questions; see section 5 |

**Time limit of the data:** filings are from January 2022 and insider forms from Q1 2022. Every question must say "in this dataset". The answers are not current facts.

## 4. Architecture

```
SEC files -> normalise -> same facts -> Postgres (tables + full-text)      -> sql arm
                                     -> Postgres + pgvector (embeddings)   -> vector arm
                                     -> Neo4j (nodes, links, text chunks)  -> kg arm
                                                    all three              -> router arm
questions + gold answers -> runner -> saved answers -> scorer -> report
```

| Part | Choice | Reason |
|---|---|---|
| Language | Python 3.12+ | The data, statistics and database tools are all available in it |
| SQL + vector | `pgvector/pgvector:1.0.0-pg17` in Docker | One container serves two arms |
| Graph | Neo4j Community in Docker, exact version pinned at setup | The earlier test could not include Neo4j; this closes that gap |
| Embeddings | `all-MiniLM-L6-v2`, included in the dataset repo | Runs locally, no API cost |
| LLM | One model, temperature 0 where the model allows it, set in `config.yaml` | The engine must be the only variable |

### Fairness rules (most important part of this spec)

1. **Same facts.** Every arm holds all companies, filings, insider links, subsidiaries and text.
   - `sql`: tables, plus chunk text with Postgres full-text search.
   - `vector`: text chunks, plus each structured row written as one plain sentence, then embedded.
   - `kg`: nodes and links, plus chunk text with a Neo4j full-text index. No vector index.
2. **Same chunks.** All arms use identical chunk text and chunk IDs.
3. **Same effort.** Each arm gets the same answer prompt, a schema description of similar length, and at most 3 tool calls per question.
4. **Same tuning.** Tune only on the 24 development questions. Freeze all prompts before the test questions run. Record the git commit of the freeze.
5. **Same repair policy.** A failed query returns its error text to the LLM and uses one of the 3 calls.
6. **Read-only access.** Database users for the arms cannot write. Each query has a 30-second limit.

The `kg` arm may use query templates as tools (`find_company`, `shortest_path`, `within_hops`) as well as free Cypher. If it does, the `sql` arm gets the same operations as SQL functions. Reason: a student project (`CodeAlekh/vector-vs-graph-rag`) reports about 10% accuracy with LLM-written Cypher, so a free-Cypher test alone would measure the LLM, not the graph.

## 5. Questions: 120 test + 24 development

20 test and 4 development questions per type.

| Type | Example | Gold answer source | Expected winner (hypothesis) |
|---|---|---|---|
| 1. Lookup | Which companies list insider X as a director? | Python | SQL or KG |
| 2. Totals | Which company has the most distinct directors? | Python | SQL |
| 3. Multi-hop | What is the shortest director path from company A to company B? | Python (NetworkX) | KG |
| 4. Meaning | What does company A say about supply shortages? | Human | Vector |
| 5. Text + links | Of the companies one board hop from A that have 10-K text here, which mention cyber attacks as a risk? | Python for links, human for text | Router |
| 6. No answer | Who audits company Z? (not in the data) | Checked absent | None |

Rules:

- **Multi-hop mix:** 5 questions each at 1, 2, 3 and 4 board hops, so the report can show accuracy by depth.
- **Several valid paths:** any path of the correct length passes if every link exists in the data. Score the path with code, not with an LLM.
- **Type 5 has thin data.** Before writing them, count how many valid questions exist. If fewer than 24, reduce the number and say so in the report. Do not repeat near-identical questions.
- **Wording:** a question must not name a table, a link type or an engine.
- **Order:** write all questions before any arm runs.

### Worked examples (verified against the data)

| Question | Gold answer |
|---|---|
| Which company has the most distinct directors in this dataset? | nCino, Inc., with 29 |
| How many companies have the industry "Pharmaceutical Preparations"? | 336 |
| Give a shortest director path from Lockheed Martin to Cheniere Energy. | 2 board hops. One valid path: Lockheed Martin → Vicki Hollub → Occidental Petroleum → Vicky Bailey → Cheniere Energy |

Use these three as unit tests for the gold-answer code. Do not use them as test questions.

## 6. Measures

| Measure | How |
|---|---|
| Correct | Exact match for IDs, numbers and sets; path check for paths; LLM judge only for types 4 and 5 |
| Wrong but confident | Gave a wrong answer instead of abstaining. Reported separately because it harms users most |
| Abstained | Said "not in the data" when an answer exists |
| Time | Total time, and database time alone |
| Cost | Input and output tokens per question |
| Build effort | Load time and storage per arm |

**LLM judge check:** a human scores 30 judged answers. If the human and the judge agree on fewer than 27, fix the judge before publishing.

**Statistics**

- Run each question 3 times per arm. A question counts as solved when at least 2 of 3 runs are correct.
- Compare arms with the exact McNemar test on the same questions, and give 95% bootstrap intervals.
- With 20 questions per type, a 5–0 split is not significant (p = 0.06) and 6–0 is (p = 0.03). Label smaller gaps "no clear difference".
- Types 1–6 have three main arm pairs each. Apply the Holm correction across these 18 tests.

## 7. Speed track (separate from accuracy)

The SEC network is sparse, so it cannot show where dense links hurt SQL. Use generated data for speed.

- Start from `references/bench_sparse.py` and `references/bench_dense.py`. They compare Postgres, DuckDB and Kuzu, and check that all answers match. Paths are hard-coded, so port them; do not run them as they are.
- Replace Kuzu with Neo4j. The Kuzu project was archived in October 2025.
- Sweep links per node (5, 10, 25, 50, 100) against hops (1–6).
- Write each query in two styles, simple and optimised. Earlier results changed by about 90× from style alone.
- Report median and slowest time, warm cache, one user, and the machine used.

Earlier result to confirm or reject with Neo4j: at 10 links per node Postgres won through 4 hops; at 100 links per node the graph engine was 13× faster at 3 hops and 56× faster at 5.

## 8. Milestones

Each milestone works end to end before the next one starts.

| # | Build | What the user sees | Done when |
|---|---|---|---|
| 1 | Setup and load | `make up && make load` fills both databases | Counts match section 3 in both databases |
| 2 | Thin slice: 1 lookup question through 3 arms | Three answers side by side in the terminal | Correct, time and tokens are saved for each arm |
| 3 | Question set and gold answers | A reviewable `questions.csv` | Worked examples pass; owner approves types 4 and 5 |
| 4 | Full arms, tuned on development questions | Development score per arm | Prompts frozen and commit recorded |
| 5 | Test run and scoring | `make score` prints the results table | Re-scoring gives identical numbers with no LLM calls |
| 6 | Speed track with Neo4j | Chart: where graph becomes faster than SQL | All engines return the same answers |
| 7 | Router arm | A fourth column in the results | Router choice is logged for each question |
| 8 | Report and README | Decision table, limits, one-command re-run | A fresh clone reproduces the tables |

**Stop and ask the owner:**

- After milestone 3 (approve questions).
- Before the first paid LLM call in any milestone, and again before milestone 5 (approve cost). Show the estimated cost each time.

**Before the first paid LLM call:** build the spend tracking and the hard stop described in section 9.

## 9. Cost control

- The test run is 120 questions × 4 arms × 3 runs = 1,440 attempts.
- Planning estimate: about 6M tokens in total. Basis: a similar published study averaged about 4,350 tokens per attempt. Measure the real average in milestone 4 and update this figure.
- `make estimate` prints the expected cost at the current model price. Show it to the owner at each cost approval in section 8.
- `max_spend_usd` in `config.yaml` is a total for the whole project, not per run. Default: 25. It covers every paid LLM call in every milestone, including tuning, the LLM judge and the router.
- Record the cost of every paid call in one saved running total that survives restarts. All paid calls stop when the total reaches the limit.
- Build this tracking and the hard stop before the first paid LLM call.
- Save every answer. A restart must not pay for the same attempt twice.

## 10. Repo layout

```
SPEC.md  README.md  Makefile  docker-compose.yml  config.yaml
src/load/      normalise and load
src/arms/      sql.py  vector.py  kg.py  router.py   (same interface)
src/gold/      gold answers; must not import from src/arms or use a database
src/score/     scoring and statistics
src/speed/     speed track
questions/     dev.jsonl  test.jsonl
results/       saved answers and tables
data/          downloaded, gitignored
references/    cloned repos and earlier scripts, gitignored
```

Every arm has one function: `answer(question) -> {answer, evidence_ids, abstained, tokens, db_ms, total_ms}`.

## 11. How to use the reference repos

| Repo | Use | Do not |
|---|---|---|
| `GraphRAG-Bench/GraphRAG-Benchmark` (MIT) | Read its question levels and metric code. Keep the licence notice if you copy code | Use its data: it has no tables, so the SQL arm cannot compete |
| `CodeAlekh/vector-vs-graph-rag` (no licence file) | Read the README section "What didn't work" | Copy its code |

## 12. Assumptions

1. Python is acceptable for this project.
2. Docker Desktop runs on the laptop with about 8 GB of memory available to it.
3. The owner can review about 48 questions by hand (types 4 and 5).
4. One LLM is enough for version 1. Results may differ with another model, and the report must say so.

## 13. Main decision: which graph database

| Option | Gain | Cost |
|---|---|---|
| **Neo4j Community (chosen)** | Widely known; answers the open question from the first test | Heavier: a separate server with its own memory settings |
| LadybugDB (active successor to Kuzu) | Runs inside the Python process; closest to the first test | Less known; results persuade fewer readers |

Reason: readers will ask "but what about Neo4j?" first. LadybugDB can be added to the speed track later.
