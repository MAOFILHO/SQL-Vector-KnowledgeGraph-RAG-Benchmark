# 13: Score development answers with code

**What to build:** One tuning command runs the arms on the development questions and prints a score per arm and question type. Code scores lookup, totals, multi-hop, text + links and no-answer. Meaning shows "not scored". This is tested with fake LLM responses.

**Blocked by:** 10 (Owner reviews the questions)

**Status:** resolved

- [x] IDs, numbers and sets need an exact match. Paths are checked with code against the data
- [x] A text + links answer is correct only if its full list of companies matches exactly. How many companies were right, missed and wrongly added is also shown per arm, as a description only (tested)
- [x] The development score is reported by question type. A single number per arm is the average of the scores per type, so the 4 extra meaning questions get no extra weight (tested)
- [x] Wrong-but-confident and abstained are reported separately from correct
- [x] Time, database time and tokens are shown per arm
- [x] Scores come from saved answers, so scoring again makes no LLM calls
- [x] A test fails if the tuning command loads the test question file, directly or through any shared code
- [x] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used

## Comments

- 2026-12-29: Done, with a pretend LLM and no paid calls. `make tune` runs all four arms on the 28 development questions and prints the scores. Notes for later tickets:
  - `make tune` is always free. The pretend LLM knows the right answers and gets some wrong on purpose, so its scores (55% for every arm) only show that the scoring works.
  - The paid way, for ticket 15, after the owner's yes: `uv run python -m src.tune --paid --round 1 --calls 10`. It uses the spending limit of ticket 06. It has never been run with the real LLM. `--calls` counts LLM calls, not finished answers: one answer needs several calls.
  - Each paid round saves its answers in its own file, `results/attempts/tuning-round-<N>.jsonl`. Saved answers are never asked again, so use a new round after each prompt change.
  - `uv run python -m src.tune --score --round 1` only scores the saved answers. It uses no LLM and no database.
  - Verdicts are worked out again each time from the saved answers. Paths are checked against the source files.
  - There is one more outcome than in SPEC section 6: "no final answer", when an arm ends without an answer for a reason other than the token limit. It is not counted as wrong but confident.
  - The average is shown only when an arm has answered all 28 questions. Meaning is left out of it until the judge exists (ticket 14).
  - The test that keeps the test questions hidden is in `tests/test_tune.py` and `tests/test_arms.py`. It stops any opening of `test.jsonl` or `questions.csv` by Python code in the command.
  - `test_one_command_times_every_engine_and_cleans_up` (speed track) failed once in the full test run and passed on its own. It compares all containers and databases before and after, and other test files add and remove theirs at the same time. That is the likely cause, but it is not confirmed.
