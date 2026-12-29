# 05: Add the vector and kg arms side by side

**What to build:** The same command shows three answers side by side, from `sql`, `vector` and `kg`, each using its own real database queries and fake LLM responses.

**Blocked by:** 04 (Answer one lookup question with the sql arm)

**Status:** resolved

- [x] Each arm shows and saves its answer, correctness, time and fake tokens
- [x] All arms use the same answer prompt, call limit, repair policy and 30-second query limit
- [x] The schema descriptions are of similar length, and a test checks this
- [x] No arm can write to its database
- [x] Answers can cite chunk IDs or row evidence in the same format for every arm

## Comments

- 2026-12-29: Done. `make ask` shows the three answers side by side. Notes for later tickets:
  - The evidence ID formats moved into the shared `answer_prompt` in `config.yaml`, so every arm gets the same text.
  - The `vector` arm has one tool, `search`, with a query text and two options: the kind of passage, and how many to return (10 unless set). It compares every passage.
  - Embedding the query is saved as `embedding_ms`. It is in `total_ms` but not in `db_ms`.
  - Time spent dropping the unread rows of a cut result is left out of the times, for every arm (`finish` in `src/arms/arm.py`).
  - The `kg` arm has its own cut-off at the 30-second limit, so a path search that ignores the server's limit no longer holds up the arm. **The server can still work on such a search after the cut-off:** one ran about 32 seconds longer. That can slow the queries after it, so tickets 11 and 18 must deal with it before times are reported.
  - The first query after a database starts is much slower. Ticket 18 should warm up all engines first.
  - Cypher does not report a misspelled property. It returns empty values, where SQL gives an error. Decide in ticket 11 if the `kg` arm should pass on Neo4j's warnings.
  - The descriptions are 1,175 (`sql`), 1,302 (`vector`) and 1,333 (`kg`) characters. A test allows a difference of 20%, with and without the tool definitions.
