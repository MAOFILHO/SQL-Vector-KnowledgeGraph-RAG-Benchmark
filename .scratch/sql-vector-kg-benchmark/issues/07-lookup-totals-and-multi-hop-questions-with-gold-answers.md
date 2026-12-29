# 07: Lookup, totals and multi-hop questions with gold answers

**What to build:** The lookup, totals and multi-hop questions exist with gold answers computed by independent Python code: 80 test questions and 12 development questions, shown in a readable `questions.csv`.

**Blocked by:** 05 (Add the vector and kg arms side by side), 06 (Track spending and stop at the limit)

**Status:** ready-for-agent

- [ ] The three worked examples in SPEC section 5 pass as unit tests and are not used as questions
- [ ] The gold code does not import from the arms or use a database (tested)
- [ ] Counts: 20 test and 4 development questions each for lookup and totals. Multi-hop has 10 test and 1 development question at each of 1, 2, 3 and 4 board hops
- [ ] Any shortest path passes if its length is right and every link exists in the data
- [ ] Some lookup questions use names shared by more than one ID, and their gold answers handle this
- [ ] Questions follow the data trap rules in SPEC section 3, say "in this dataset", and name no table, link type or engine
- [ ] Development and test questions are in separate files, with no question in both
- [ ] No arm runs on any of these questions in this ticket

## Comments

- 2026-12-28: The four role fields in `owner_edges.jsonl` are wrong on 845 rows (see the data traps in SPEC section 3). The gold answers must use the corrected fields from `src/load/normalise.py`, never the source fields. "DirectorOther" counts as a director. `tests/test_roles.py` holds the expected network counts.
