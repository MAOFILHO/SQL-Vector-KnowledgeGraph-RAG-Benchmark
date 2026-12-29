# 04: Answer one lookup question with the sql arm

**What to build:** One command asks one lookup question through the `sql` arm with fake LLM responses. Real database queries run. The terminal shows the answer, correctness, time and fake tokens, and the attempt is saved.

**Blocked by:** 03 (Put the same text chunks in every engine)

**Status:** resolved

- [x] The arm has the interface in SPEC section 10: answer, evidence IDs, abstained, tokens, database time and total time
- [x] The question is a throwaway example. It never goes into the development or test questions
- [x] At most 3 tool calls per question. A failed query returns its error text to the LLM and uses one call (both tested)
- [x] The LLM client can be replaced with a fake one, and tests never call the real API
- [x] Every attempt is saved. A restart skips attempts that are already saved (tested)
- [x] Model, effort and prompts come from config, so all arms share them

## Comments

- 2026-12-29: Done. `make ask` runs the example. Notes for later tickets:
  - The example asks about the insider John W. Rogers Jr. (owner CIK 938885). Do not use that insider in a development or test question.
  - There is no real LLM client yet. Ticket 06 adds it with the spend tracking, behind the `LLM` interface in `src/arms/llm.py`. It must pass on the stop reason of each reply, so that `reply_cut_off` works.
  - `src/arms/arm.py` holds what all arms share (call limit, error handling, answer format). A new arm adds only a schema text and its tools. The evidence ID formats are in the schema text of `src/arms/sql.py`, and are the passage IDs of the vector store. Ticket 05 should share that text between the arms.
  - `answer` is a list: CIKs for companies, owner CIKs for insiders, the steps of a path, or one number or text.
  - Our own additions, the same for every arm: a query result is cut at 12,000 characters (in `config.yaml`).
  - A badly formed final answer can be corrected only while replies are left (4 per question).
  - A saved attempt is found by question, arm and run number, not by prompt. After a prompt change, ticket 15 must use a new file, or old answers are reused.
  - SQL from the LLM cannot change the time limit for later queries, and SQL that breaks the connection only counts as a failed call (both tested).
- 2026-12-29: Three changes asked for by the owner:
  - Effort is `medium` for all arms, the default of Haiku 5.5. At `low` it may skip searches or stop early.
  - `max_output_tokens` is 16,000, for thinking and the answer together. A reply that still hits it ends the attempt, which is saved with `reply_cut_off` and no answer. Nothing from the unfinished reply is used. Tickets 17 and 21 report these separately.
  - Each saved call has `result_cut` and `original_length` (characters). How it is measured changed; see the next comment.
- 2026-12-29: Last change asked for by the owner. Measuring the original length never makes a query fail. It stops at 1,000,000 characters or at the time limit, and the call is then saved with `original_length_at_least`. Its time is saved as `measuring_ms` and left out of `ms`, `db_ms` and `total_ms`. The rule is in `format_rows` in `src/arms/arm.py`. Every arm must use it, and must pass rows one at a time that raise `QueryFailed` on a database error.
