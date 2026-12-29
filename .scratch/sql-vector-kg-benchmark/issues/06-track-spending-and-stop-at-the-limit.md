# 06: Track spending and stop at the limit

**What to build:** Every paid call adds its cost to one saved project total. Paid calls stop at the limit in config ($10). `make estimate` shows the expected cost. This is all tested with fake responses; no paid call is made.

**Blocked by:** 04 (Answer one lookup question with the sql arm)

**Status:** resolved

- [x] The total covers tuning, the test run and the judge, for all arms, and survives restarts
- [x] No paid call starts if its highest possible cost does not fit in what is left (tested)
- [x] Before a batch is sent, its highest possible cost is checked and reserved. The real cost replaces the reservation afterwards
- [x] Costs include thinking tokens as output, the batch discount, and the higher price for prompts over 100,000 tokens
- [x] The key is read only from `BENCH_ANTHROPIC_API_KEY` in `.env` and passed explicitly. If it is missing, the program stops, even when `ANTHROPIC_API_KEY` is set (tested)
- [x] All four arms run on one question and repeat before the next one starts, so that if spending stops the run, every arm has answered the same questions. Such a group starts only if the highest possible cost of all its unsaved attempts fits in what is left (tested)
- [x] Before a paid run starts, its estimated cost is compared with the money left. If it does not fit, the program stops and asks the owner (tested)
- [x] `make estimate` shows money spent, money left and the expected cost of each remaining part. It uses question counts from config, so it never opens the test questions
- [x] Paid runs can stop after a set number of calls and report the real cost per call

## Comments

- 2026-12-29: Done, with fake responses only. No paid call was made. Notes for later tickets:
  - The total is in `results/spending.jsonl` (`src/spending.py`). It is not in git, so that switching branches cannot bring back an older total. **Do not delete it, and do not make paid calls from another copy of the repo:** either one starts a new total at $0.
  - A call whose real cost is unknown (a crash, a lost connection, a server error) keeps counting at its highest possible cost. A call that the API refused counts as $0.
  - **Tickets 15 and 18:** build the arms with a `PaidRun` (`src/paid.py`) as their LLM, and give the same `PaidRun` to `run_attempts`. Without it, `run_attempts` checks no costs. Catch `PaidCallsStopped` and show its message. `max_calls=10` gives the stop after 10 calls. It counts API calls, and one answer takes up to 4, so it can stop inside an answer. That answer is asked again later.
  - **Ticket 14:** reserve a batch with `Spending.reserve(..., batch=True)`, using `most_input_tokens` for each request, and save the ID it returns next to the batch ID. After collecting the batch, call `settle` with the tokens of the calls that succeeded. Doing this twice is safe. Send `inference_geo: "global"` as `Claude` does, because US-only routing costs 10% more. `judge_model` is in `config.yaml`.
  - **Ticket 12:** `run_attempts` needs `highest_tokens` from every arm. If the router does not use the shared `Arm` as it is, its routing call must be in there.
  - A group of four answers needs about $0.22 left before it starts, although it should cost far less. This counts one token per byte, which is far more than real text needs, and four replies per answer at the 16,000-token limit.
  - `make estimate` uses the guesses from SPEC section 9 until answers have been paid for, and then the measured average for the current model.
- 2026-12-29: Two additions asked for by the owner. The rules are in SPEC section 9:
  - **Busy API:** `PaidRun` sends a call refused with 429 or 529 again, up to 5 times. The wait is saved as `api_waiting_ms` on the answer and is not in `total_ms`. It includes the time of the refused calls themselves. Refused calls do not count toward `max_calls`.
  - **Missing record:** the first paid call of a program compares the total with the `paid_usd` of all saved answers, which are the other `.jsonl` files under `results/`. `make estimate` shows a warning. Deleting saved answers never causes a stop, and a copy of a file counts once.
  - **Ticket 14:** save each verdict in a `.jsonl` file under `results/` with its cost as text in `paid_usd`, so that this check covers the judge too. `PaidRun` does not send batches, so the judge needs its own handling of a busy API, with the same rules.
