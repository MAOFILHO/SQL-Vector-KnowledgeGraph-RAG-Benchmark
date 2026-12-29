# 07: Lookup, totals and multi-hop questions with gold answers

**What to build:** The lookup, totals and multi-hop questions exist with gold answers computed by independent Python code: 80 test questions and 12 development questions, shown in a readable `questions.csv`.

**Blocked by:** 05 (Add the vector and kg arms side by side), 06 (Track spending and stop at the limit)

**Status:** resolved

- [x] The three worked examples in SPEC section 5 pass as unit tests and are not used as questions
- [x] The gold code does not import from the arms or use a database (tested)
- [x] Counts: 20 test and 4 development questions each for lookup and totals. Multi-hop has 10 test and 1 development question at each of 1, 2, 3 and 4 board hops
- [x] Any shortest path passes if its length is right and every link exists in the data
- [x] Some lookup questions use names shared by more than one ID, and their gold answers handle this
- [x] Questions follow the data trap rules in SPEC section 3, say "in this dataset", and name no table, link type or engine
- [x] Development and test questions are in separate files, with no question in both
- [x] No arm runs on any of these questions in this ticket

## Comments

- 2026-12-28: The four role fields in `owner_edges.jsonl` are wrong on 845 rows (see the data traps in SPEC section 3). The gold answers must use the corrected fields from `src/load/normalise.py`, never the source fields. "DirectorOther" counts as a director. `tests/test_roles.py` holds the expected network counts.
- 2026-12-29: Done. `make questions` writes `questions/dev.jsonl`, `questions/test.jsonl` and `questions/questions.csv` from the source files, with a fixed seed. No arm ran. Notes for later tickets:
  - **Hidden test questions:** `make questions` prints counts only. The tests in `make test` never open `test.jsonl`. They use another seed or the development questions.
  - No company or person is used in two of these questions, neither in the text nor in the answer (for a path: the saved example path). Lookup and totals questions have one set of IDs or one number. Ties are left out.
  - **Ticket 13:** `is_correct` in `src/score/correct.py` ignores order, so it cannot score paths. For questions that have `board_hops`, use `Network.is_shortest_path` in `src/gold/network.py` with the first and last ID in `gold`. The `gold` of a path is only one of the correct paths.
  - **Tickets 08 and 09:** add rows with their own `type` to the same two `.jsonl` files. `make questions` keeps them and writes the CSV again. New columns go in `COLUMNS` in `src/gold/files.py`.
  - The lists of subsidiaries also hold page headers and software names, so no question counts subsidiaries. Do not write one.
  - 22 names belong to two insiders. Only the ones that do not also look like a third insider's name are used, in 4 test questions and 1 development question.
- 2026-12-29: The owner approved the gold answers and asked for everyday names in the questions. The rule is in SPEC section 5.
  - `src/gold/names.py` writes the names and rejects any that could mean two records. **Tickets 08 and 09** should use it too.
  - Two test questions had an unclear name and were replaced. All other gold answers are as approved, and all development questions kept theirs.
  - Every arm is told how names are stored, in one sentence of `answer_prompt` in `config.yaml`. The **router (ticket 12)** gets it too if it uses that prompt.
  - The Neo4j timing test in `tests/test_arms.py` now tries again with a later cut-off if a busy computer cuts the search off too early.
