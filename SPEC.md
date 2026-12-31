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

**It supports multi-hop questions.** 1,837 directors sit on two or more boards. The largest group joined by shared directors has 1,203 companies. Lockheed Martin reaches 3 companies at 1 board hop, 16 more at 2, and 53 more at 3. These counts use the corrected roles (see the data traps).

### Data traps

| Trap | Rule |
|---|---|
| `sections.jsonl` has `company_cik` on all 409 rows, and it agrees with `filings.jsonl` | Use it directly. No join is needed |
| `subsidiaries.jurisdiction` sometimes holds a company name | Do not ask questions about jurisdiction |
| `auditors.jsonl` has 20 rows, and some 10-K text names the auditor | Do not load it. Do not ask about auditors, not even as a "no answer" question |
| 81 insider rows have a blank insider name and a blank company name | Keep the row. Match on `owner_cik` and `issuer_cik`. Do not ask about these insiders by name. Two companies have no name in any file: do not ask about them by name |
| 22 full names belong to more than one ID | Use some of these on purpose in lookup questions |
| 845 insider rows join role names without a comma ("DirectorOther", "OfficerOther", "TenPercentOwnerOther"), and their `is_director`, `is_officer`, `is_ten_pct_owner` and `is_other` fields are wrong | Set all four fields from the `relationship` text, in the shared normalise step. All arms and the gold answers use the corrected fields, never the ones in the source file |
| Filings have two web addresses, `index_url` and `primary_doc_url`. They would make the embeddings worse | Leave them out of every arm, so that all arms hold the same facts. Do not ask about them |
| Amended forms (`3/A`, `4/A`, `5/A`) repeat facts | Count distinct insiders or companies, not rows |
| Company names vary or are blank for the same ID | Use one name per `cik`: from `companies.jsonl` first, then the latest non-blank name in `owner_edges.jsonl` |
| Only 22 companies with 10-K text share a director with another company (15 of them in the large network) | This limits "text + links" questions; see section 5 |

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
| Language | Python 3.12, pinned for this project with uv. Do not change the Homebrew Python | The data, statistics and database tools are all available in it |
| SQL + vector | `pgvector/pgvector:1.0.0-pg17` in Docker | One container serves two arms |
| Ports | Set in `config.yaml`. Default: Postgres 5434, Neo4j 7474 and 7687. Never 5432 or 5433 | Another project on this machine uses 5432 and 5433 |
| Graph | Neo4j Community in Docker, exact version pinned at setup | The earlier test could not include Neo4j; this closes that gap |
| Embeddings | `all-MiniLM-L6-v2`, included in the dataset repo | Runs locally, no API cost |
| LLM for all arms | Claude Haiku 5.5 (`claude-haiku-5-5`), set as `arm_model` in `config.yaml`. Normal API calls, never batch, because we measure latency. Effort `medium` for every arm, which is the default of the model: at `low` it may skip searches or stop early. At most 16,000 output tokens per reply (`max_output_tokens`), because thinking counts toward that limit too. Temperature 0 only if the model accepts it | The engine must be the only variable |
| LLM judge | Claude Sonnet 5.6 (`claude-sonnet-5-6`), set separately as `judge_model` in `config.yaml`. Always through the Message Batches API | A stronger model than the one it judges; batch calls cost 50% less |
| API key | Read `BENCH_ANTHROPIC_API_KEY` from `.env` (gitignored) and pass it to the client explicitly. If it is missing, stop with an error | Never read, set or fall back to `ANTHROPIC_API_KEY`: that would change how Claude Code is billed |

### Fairness rules (most important part of this spec)

1. **Same facts.** Every arm holds all companies, filings, insider links, subsidiaries and text.
   - `sql`: tables, plus chunk text with Postgres full-text search.
   - `vector`: text chunks, plus each structured row written as one plain sentence, then embedded.
   - `kg`: nodes and links, plus chunk text with a Neo4j full-text index. No vector index.
2. **Same chunks.** All arms use identical chunk text and chunk IDs.
3. **Same effort.** Each arm gets the same answer prompt, a schema description of similar length, at most 3 tool calls per question, and the same 12,000-character limit on each query result. A longer result is cut, and the LLM is told so. Every attempt records, for each call, whether the result was cut and its original length. Measuring that length stops at 1,000,000 characters, or at the 30-second limit, and the length is then recorded as "at least" that size. Measuring never makes a query fail, and its time is left out of the time measures. These rules are the same for every arm. One sentence in the shared answer prompt tells every arm how names are stored: insiders usually as LAST FIRST MIDDLE, companies sometimes in capitals with endings such as INC or /DE/.
4. **Same tuning.** Tune only on the 28 development questions. Until the freeze, tuning work must not open, print or search `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. A test fails if the tuning command loads the test file. Freeze all prompts, including the router's, before the test questions run. Record the git commit of the freeze. If development scores are poor, ask the owner before the freeze about moving all arms to Claude Sonnet 5.6.
5. **Same repair policy.** A failed query returns its error text to the LLM and uses one of the 3 calls. Neo4j gives a warning, not an error, for an unknown label, relationship type or property key (codes 01N50, 01N51 and 01N52). The LLM gets the text of these warnings with the result, and the query uses one call as usual.
6. **Read-only access.** The Postgres user for the arms cannot write. Neo4j is set to read-only after loading with `server.databases.read_only`, and a test confirms that a write fails. Each query has a 30-second limit. It applies to the query and the part of its result that the LLM gets.
7. **No leftover searches.** Some Neo4j path searches go on after the limit, even when terminated. After a cut-off, terminate the search and wait until Neo4j runs nothing else before any arm runs its next query. Save the wait with the call (`waiting_ms`), but leave it out of the database time and the total time of every arm. If Neo4j is not idle after 120 seconds, stop the run with a clear message and keep the saved answers.
8. **Same warm-up.** Before timing starts, run the same number of warm-up queries for every arm, and do not record them.

The `kg` arm may use query templates as tools (`find_company`, `shortest_path`, `within_hops`) as well as free Cypher. If it does, the `sql` arm gets the same operations as SQL functions. Reason: a student project (`CodeAlekh/vector-vs-graph-rag`) reports about 10% accuracy with LLM-written Cypher, so a free-Cypher test alone would measure the LLM, not the graph.

A template is a tool of its own in both arms, never a part of the LLM's own query. Neo4j Community cannot offer it inside free Cypher, so the `sql` arm must not have it inside free SQL. The SQL functions therefore belong to a separate read-only Postgres user, and the user that runs the LLM's own SQL has no permission to use them. A test confirms this.

**The router** works in two steps. First the LLM sees only the question and a short description of each engine, and chooses one or more engines. This is one more LLM reply, but not a tool call, because it reads no data. Then it answers with the schemas and tools of the chosen engines only, and at most 3 tool calls for all of them together. With one engine, this second step is exactly what the arm of that engine does. If it makes no valid choice, it gets all three engines, and the saved list of engines is empty. The tokens and time of the choice are in its totals, and are also saved on their own.

**Which version is frozen.** The owner set this rule on 2026-12-30, before round 3 of the tuning ran. Round 3 is the last round. It adds five sentences: two in the shared answer prompt, and one search tip in the schema description of each engine.

- The round 3 version is used for the test.
- Go back to the round 2 version (commit `53e9ac8`) only if, in round 3, at least one of these is true:
  - Any arm has a format error, as counted by the scoring code: the right facts in a form that the code cannot read.
  - `sql`, `kg` and `router` together give 2 or more "not in the data" answers to the lookup, totals and multi-hop questions.
- No other result of round 3 changes the choice. After round 3, no prompt, tool or setting changes.

**The freeze.** The owner approved the development scores and the freeze on 2026-12-30.

- Freeze commit: `201ff0c9769431de7558c621b529842951aef87f`, with the git tag `freeze-v1`. Fingerprint of all frozen files together: `862f7dae9fcae6c70f0109df9dcf8dd44853ff504fd97fb143a3eae4b4cf9cfd`.
- `freeze.json` holds a fingerprint of every file that can change a result: the settings (prompts, models, limits), the arms with their data descriptions and tools, the versions without ready-made tools, the router, the judge, the scoring rules, the questions and gold answers, the loading code, the library versions and the exact database images. `src/freeze.py` has the full list.
- The first paid call of the test run, the extra test or their judge first checks all these files, and that the dataset copy is unchanged. If anything differs, no paid call is made.
- The statistics in section 6 are built after the freeze (ticket 17). Their rules are the ones in this file at the freeze commit.
- If a frozen file must change, for example because of a bug, stop and ask the owner. Never replace `freeze.json` without a yes.

**Extra test: multi-hop and text + links without ready-made tools.** It shows how much of these results comes from the templates and how much from the queries that the LLM writes itself.

- Only the `sql` and `kg` arms, only the 40 multi-hop and the 20 text + links test questions, 3 runs each: 360 attempts.
- `find_company`, `shortest_path` and `within_hops` are removed. Everything else is the same as in the frozen arms: model, effort, prompts, schema descriptions, 3 tool calls and all limits.
- Do not tune for it separately, and do not run it on the test questions before the freeze.
- Its answers are saved under their own arm names, `sql-no-templates` and `kg-no-templates`, so they never mix with the main results.
- It is descriptive only: see section 6.

## 5. Questions: 140 test + 28 development

20 test questions per type, except multi-hop, which has 40. 4 development questions per type, except meaning, which has 8, so that the owner can check the judge on 30 different answers.

| Type | Example | Gold answer source | Expected winner (hypothesis) |
|---|---|---|---|
| 1. Lookup | Which companies list insider X as a director? | Python | SQL or KG |
| 2. Totals | Which company has the most distinct directors? | Python | SQL |
| 3. Multi-hop | What is the shortest director path from company A to company B? | Python (NetworkX) | KG |
| 4. Meaning | What does company A say about supply shortages? | Human | Vector |
| 5. Text + links | Of the companies within 3 board hops of Exelon that have 10-K text here, which discuss ransomware? | Python for links, human for text | Router |
| 6. No answer | What Scope 3 emissions did Lockheed Martin report? (not in the data) | Checked absent from tables and text | None |

Rules:

- **Multi-hop mix:** 10 test questions and 1 development question each at 1, 2, 3 and 4 board hops, so the report can show accuracy by depth.
- **Several valid paths:** any path of the correct length passes if every link exists in the data. Score the path with code, not with an LLM.
- **Type 5 candidates:** a candidate is a company with 10-K text within 3 board hops of company A, not counting A itself. Each question needs at least 2 candidates. No two questions, test or development, may have the same candidate group. The data offers 87 different groups.
- **Type 5 topics:** use topics that some candidates discuss and others do not. 17 companies can appear in a group of 2 or more, so use topics that about 4 to 13 of the 17 discuss. By keyword count: ransomware 8, GDPR 10, hurricanes 9, export controls 7. A human confirms each one. Do not use cyber attacks: nearly every company mentions them.
- **Type 5 limit, state it in the report:** only 22 companies with text share a director with another company, and only 17 of them can appear in these questions. The questions reuse the same companies' text, so they are not fully independent.
- **Type 6 check:** confirm that the answer is absent from the tables AND from the 10-K text, with a keyword search and then a human look at any match.
- **Type 4 answers:** each gold answer is split into "must include" (the fewest points that a correct answer needs) and "optional" (true extra detail). The owner approves both parts with the question. If a point allows alternatives, it says that either one is enough. When the passage lists several points of equal weight, "must include" is any two of them, unless the question asks for all.
- **Wording:** a question must not name a table, a link type or an engine.
- **Names:** write companies, people and industries the way a person would: "Stephen Steinour", not "STEINOUR STEPHEN D"; "Skyworks Solutions", not "SKYWORKS SOLUTIONS, INC."; industries in normal words and case. Code checks that each name points to exactly one record in the source files, also for people with the same first and last name. If it does not, add the middle initial or replace the question. Only questions about a name that two insiders share keep the exact stored name.
- **Extra development questions:** the companies of `dev-meaning-05` to `dev-meaning-08` are not in any other question, development or test.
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
| Correct | Exact match for IDs, numbers and sets; path check for paths; LLM judge only for type 4; code scores all other types. A type 5 answer is a list of companies, and the full list must match exactly |
| Correct with proof | Type 4 only: a correct answer whose cited passages really support it, as recorded by the judge. Shown as a separate number for each arm. The main score stays "correct" |
| Companies right, missed and wrongly added | Type 5 only: counted by code for each arm. Descriptive only |
| Wrong but confident | Gave a wrong answer instead of abstaining. Reported separately because it harms users most |
| Format error | An answer with the right facts that the scoring code cannot read, for example a name beside each ID. It stays wrong in the main score, and is also counted on its own for each arm. Code decides this: it reads the IDs in the answer, and accepts a name without an ID only if it is the exact stored name of one record |
| Abstained | Said "not in the data" when an answer exists |
| Reply cut off | A reply hit the output token limit, so there is no final answer. The question is not solved, but the attempt is marked and reported separately, never as an ordinary wrong answer |
| Result cut | How often a query result was longer than 12,000 characters, per arm and question type |
| Time | Total time, and database time alone. Waiting for a busy API is saved on its own (`api_waiting_ms`) and is in neither. The vector arm embeds each query before it searches: that time is in the total, not in the database time, and is also saved on its own |
| Cost | Input and output tokens per question |
| Build effort | Load time and storage per arm |

**LLM judge**

- Send it only the question, the gold answer, the arm's answer and the text of the cited evidence (`evidence_ids`). Never send full documents.
- The judge scores type 4 only.
- **Type 4 rule:** the judge accepts an answer that has every "must include" point, in any wording, and nothing that contradicts the passage. Missing optional details never make an answer wrong. So for type 4 the judge also gets the "must include" and "optional" lists and the short passage that proves the gold answer.
- During tuning, use it once per final development score, not on every round. In the other rounds, code scores types 1, 2, 3, 5 and 6, and type 4 has no score.
- **Development score:** report it by question type. If one number per arm is needed, use the average of the scores per type, so that every type has the same weight. The 4 extra meaning questions then get no extra weight during tuning.
- **Judge check, before the test run:** the final development score has 32 judged answers (8 meaning questions × 4 arms). It is compared with **AI-suggested scores, confirmed by the owner**, for 30 answers: 22 of these real ones, and 8 made-up answers that are wrong or incomplete, some of them convincing. The 30 are prepared before the scoring starts (changed by the owner on 2026-12-30).
  - Another AI suggested all 30 scores, and the owner confirmed them. Always call them "AI-suggested scores, confirmed by the owner", never "human scores". This check is weaker evidence than scores that a person made alone.
  - The 22 are picked at random with a fixed seed, spread as evenly as possible over the four arms and the 8 questions. All 30 are then shuffled.
  - The owner does not see which answers are made up, the name of the arm or the judge's score until all 30 scores are confirmed. The judge makes no paid call before that.
  - The judge scores the 30 and the 10 other real answers. The made-up answers are clearly labelled in the saved file and never count in any arm's score.
  - Report separately how often the judge accepted a wrong answer and how often it rejected a right one. The AI-suggested score, confirmed by the owner, decides what is right, also for a made-up answer. Show every disagreement with both reasons.
  - If the judge agrees on fewer than 27 of the 30, stop, show the owner the disagreements and suggest a fix to the judge prompt. The made-up answers count in the 27 of 30.
- **Second judge check, after the test run** (added by the owner on 2026-12-30, before the test run): the owner scores 15 judged meaning test answers alone, without help from any AI.
  - The 15 are picked after the test run and the judge are finished, and before the owner sees any meaning result. Until the owner has scored all 15, no meaning score of the test run is shown, and no average that includes one.
  - They are picked at random with a fixed seed, spread as evenly as possible over the four arms. At least 5 are answers that the judge marked wrong, or all of them if there are fewer than 5.
  - The arm and the judge's score stay hidden until all 15 are scored. The owner is not told how many of the 15 the judge marked wrong.
  - Report the agreement as a number out of 15. Because wrong answers are picked on purpose, it is not an estimate of the agreement over all 240 answers.
  - Do not change the judge, the prompts or any score because of it. If fewer than 13 of the 15 agree, the report must say that the meaning scores are not reliable.

**Statistics**

- Run each question 3 times per arm. A question counts as solved when at least 2 of 3 runs are correct.
- Test one main comparison per type with the exact McNemar test on the same questions. These are fixed in advance:

| Type | Main comparison |
|---|---|
| 1. Lookup | `sql` vs `kg` |
| 2. Totals | `sql` vs `kg` |
| 3. Multi-hop | `kg` vs `sql` |
| 4. Meaning | `vector` vs `sql` |
| 5. Text + links | `router` vs `kg` |
| 6. No answer | `vector` vs `kg` |

- Apply the Holm correction across these 6 tests. Everything else, including accuracy by hop depth, is descriptive only: no p-values and no claimed winner.
- The extra test "without ready-made tools" (section 4) is descriptive only too. Show it next to the main multi-hop and text + links results, one type at a time, for `sql` and `kg` with and without the templates. It is not one of the 6 main comparisons and does not change the Holm correction.
- Give 95% bootstrap intervals for each arm's score.
- A split counts only the questions that one arm solved and the other did not. With Holm, the smallest of the 6 p-values must be at most 0.0083, which needs at least an 8–0 split (p = 0.008). A 6–0 split (p = 0.03) is significant only if the other five tests have already passed. Label any result that fails "no clear difference".

## 7. Speed track (separate from accuracy)

The SEC network is sparse, so it cannot show where dense links hurt SQL. Use generated data for speed.

- Start from `references/bench_sparse.py` and `references/bench_dense.py`. They compare Postgres, DuckDB and Kuzu, and check that all answers match. Paths are hard-coded, so port them; do not run them as they are.
- Replace Kuzu with Neo4j. The Kuzu project was archived in October 2025.
- Sweep links per node (5, 10, 25, 50, 100) against hops (1–6), with 20,000 nodes. Add one run with 200,000 nodes at 10 links per node, to match the earlier sparse test.
- Use separate databases for the generated data. The benchmark databases stay loaded and read-only.
- Write each query in two styles, simple and optimised. Earlier results changed by about 90× from style alone.
  - Added on 2026-12-31, after the results were published: a third Postgres style, "traversal", because a reader's question showed that the recursive query repeated work. See ticket 23 (`.scratch/sql-vector-kg-benchmark/issues/23-add-a-postgres-traversal-to-the-speed-track.md`) and `results/speed-summary.md`.
- Limit each query to 60 seconds. Report a timeout as a timeout, never as a time. After one, skip deeper hops for that query style on that engine and link density, and mark them as skipped.
- Stop all other Docker containers first, including the owner's other project. Ask before stopping them, and restart them afterwards.
- Report median and slowest time, warm cache, one user, and the machine used.

Earlier result to confirm or reject with Neo4j: at 10 links per node Postgres won through 4 hops; at 100 links per node the graph engine was 13× faster at 3 hops and 56× faster at 5.

## 8. Milestones

Each milestone works end to end before the next one starts, with one exception: milestone 6 (speed track) may start once both databases are loaded (ticket 2). Never run the speed track at the same time as the milestone 5 test run, because each would distort the other's times. Milestone 7 needs both milestones 5 and 6.

| # | Build | What the user sees | Done when |
|---|---|---|---|
| 1 | Setup and load | `make up && make load` fills both databases | Counts match section 3 in both databases |
| 2 | Thin slice: 1 lookup question through 3 arms, with fake LLM responses | Three answers side by side in the terminal | Real database queries run; correct, time and (fake) tokens are saved for each arm; spend tracking and hard stop are tested |
| 3 | Question set and gold answers | A reviewable `questions.csv` | Worked examples pass; type 6 answers checked absent; owner approves types 4 and 5 |
| 4 | All four arms, including the router, tuned on development questions | Development score per arm | Router choice is logged for each question; judge check passed; prompts frozen and commit recorded |
| 5 | Test run and scoring | `make score` prints the results table | The extra test without ready-made tools is saved too. Re-scoring gives identical numbers with no LLM calls |
| 6 | Speed track with Neo4j | Chart: where graph becomes faster than SQL | All engines return the same answers |
| 7 | Report and README | Decision table, limits, one-command re-run | A fresh clone reproduces the tables |

**Stop and ask the owner:**

- After milestone 3 (approve questions).
- Before the prompt freeze in milestone 4, if development scores are poor (decide whether to move to Sonnet).
- Before the first paid LLM call in any milestone, and again before milestone 5 (approve cost). Show the estimated cost each time.
- After the first 10 paid arm calls, and after a first batch of 10 judge calls. Show the real cost per call and an updated total estimate, and wait for a yes each time.
- If the judge check fails (section 6).

**Before the first paid LLM call:** build the spend tracking and the hard stop described in section 9.

## 9. Cost control

- The test run is 140 questions × 4 arms × 3 runs = 1,680 attempts.
- The extra test "without ready-made tools" is 60 questions (40 multi-hop, 20 text + links) × 2 arms × 3 runs = 360 attempts. It runs after the main test run, so that it never uses money that the main run needs.
- Planning estimate, to be replaced with measured numbers in milestone 4:

| Part | Calls | Input tokens | Output tokens | Cost |
|---|---|---|---|---|
| Test run, Haiku 5.5 | 1,680 attempts | 6.58M | 0.73M | $1.02 |
| Extra test, Haiku 5.5: multi-hop and text + links without ready-made tools | 360 attempts | 1.41M | 0.16M | $0.22 |
| Tuning, Haiku 5.5: 4 passes × 28 questions × 4 arms | 448 attempts | 1.75M | 0.19M | $0.27 |
| Judge, Sonnet 5.6 batch: 240 test answers | 240 calls | 0.48M | 0.12M | $1.08 |
| Judge, Sonnet 5.6 batch: final development score (32 answers) and 8 answers made up to check the judge, with one repeat allowed for | 80 calls | 0.16M | 0.04M | $0.36 |
| **Total** | | **10.38M** | **1.24M** | **about $2.96** |

- Prices per million tokens, checked on 2026-12-28: Haiku 5.5 $0.10 input and $0.50 output (prompts up to 100,000 tokens; longer prompts cost 5 times as much); Sonnet 5.6 batch $1 input and $5 output (normal price $2 and $10).
- Assumptions: 3,915 input and 435 output tokens per attempt (4,350 in total, from a similar published study; the 90/10 split is a guess); 2,000 input and 500 output tokens per judge call; 4 tuning passes (the owner lowered this from 10 on 2026-12-30, after the first 8 paid answers cost about 4 times the guess).
- Main risk: thinking tokens are billed as output, and the arms run at `medium` effort. The 435 output tokens were not measured at that effort, so replace them after the first 10 paid calls. If every output were 4 times as long, the total would be about $7.00, under the limit.
- With Sonnet 5.6 for all arms, the same plan costs about $38, which is over the limit. Moving to Sonnet needs a higher limit or a smaller plan, approved by the owner.
- Test the code with fake LLM responses. Make paid calls only for tuning, the test run, the extra test and the judge.
- `make estimate` prints the expected cost at the current model price. Show it to the owner at each cost approval in section 8.
- `max_spend_usd` in `config.yaml` is a total for the whole project, not per run. Default: 10. It covers tuning, the test run, the extra test and the judge together, for all arms including the router.
- Tuning may use at most $1.50 in total (`max_tuning_usd`), and only what is left after setting aside the expected cost of the test run, the extra test and the judge. A paid tuning run stops there.
- Record the cost of every paid call in one saved running total that survives restarts. All paid calls stop when the total reaches the limit. A batch cannot be stopped at an exact cost, so before sending one, check that its highest possible cost fits in what is left.
- The total is in `results/spending.jsonl`, which is not in git. Every saved paid answer or judge verdict also holds its own cost, as `paid_usd`. If the record is missing, or its total is lower than the cost of the saved answers, make no paid call and tell the owner.
- **Busy API.** If the API refuses a call because of rate limits (429) or overload (529), wait and send it again, up to 5 times: after 5, 10, 20, 40 and 80 seconds, or longer if its `retry-after` header says so. Then stop the run. Also stop at once if the header asks for more than 10 minutes, if the API says not to retry, or if Anthropic's own monthly limit is reached, because waiting does not help then. A refused call costs nothing, so its reservation is released: Anthropic bills "only for successful API calls" ([help centre](https://support.claude.com/en/articles/8977456-how-do-i-pay-for-my-claude-api-usage), read on 2026-12-29).
- **Unknown result.** After a timeout, a lost connection or a server error, do not send the call again, and keep its highest possible cost in the total: the same page says that a call that times out can still be charged. The automatic retries of the Anthropic SDK are off, so that no retry is hidden from the total.
- Build this tracking and the hard stop before the first paid LLM call.
- Before a paid run starts, compare its estimated cost with the money left. If it does not fit, stop and ask the owner.
- Run all four arms on one question and repeat before moving to the next, so that if spending stops the run, every arm has answered the same questions. Start such a group only if the highest possible cost of all its unsaved attempts fits in what is left.
- Save every answer. A restart must not pay for the same attempt twice.

## 10. Repo layout

```
SPEC.md  README.md  Makefile  docker-compose.yml  config.yaml
.env           API key, gitignored
src/load/      normalise and load
src/arms/      sql.py  vector.py  kg.py  router.py   (same interface)
src/gold/      gold answers; must not import from src/arms or use a database
src/score/     scoring and statistics
src/speed/     speed track
questions/     dev.jsonl  test.jsonl  questions.csv (both, for a person to read)
results/       saved answers and tables
data/          downloaded, gitignored
references/    cloned repos and earlier scripts, gitignored
```

Every arm has one function: `answer(question) -> {answer, evidence_ids, abstained, tokens, db_ms, total_ms}`. The answer also holds `model`, `reply_cut_off`, `api_waiting_ms` and `calls`: each tool call with its result, `result_cut`, `original_length`, `original_length_at_least` and time. For the router it also holds `routing`: the chosen `engines`, and the `tokens` and `ms` of the choice.

## 11. How to use the reference repos

| Repo | Use | Do not |
|---|---|---|
| `GraphRAG-Bench/GraphRAG-Benchmark` (MIT) | Read its question levels and metric code. Keep the licence notice if you copy code | Use its data: it has no tables, so the SQL arm cannot compete |
| `CodeAlekh/vector-vs-graph-rag` (no licence file) | Read the README section "What didn't work" | Copy its code |

## 12. Assumptions

1. Python is acceptable for this project.
2. Docker runs on the laptop through Colima, with 8 GB of memory assigned to it.
3. The owner can review about 48 questions by hand (types 4 and 5).
4. One LLM is enough for version 1. Results may differ with another model, and the report must say so.

## 13. Main decision: which graph database

| Option | Gain | Cost |
|---|---|---|
| **Neo4j Community (chosen)** | Widely known; answers the open question from the first test | Heavier: a separate server with its own memory settings |
| LadybugDB (active successor to Kuzu) | Runs inside the Python process; closest to the first test | Less known; results persuade fewer readers |

Reason: readers will ask "but what about Neo4j?" first. LadybugDB can be added to the speed track later.
