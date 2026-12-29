# 01: Load the structured facts into Postgres

**What to build:** `make up && make load` starts Postgres and fills it with companies, filings, insider links and subsidiaries, then prints the counts next to the expected ones. This ticket also sets up the project: pinned Python, config, containers, and one normalising step that every engine loads from.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] uv pins Python 3.12 for this project. The Homebrew Python is not changed
- [x] Postgres uses the image and port in SPEC section 4; ports come from `config.yaml`, never 5432 or 5433
- [x] Setup downloads the dataset at the pinned commit if it is missing, and never changes an existing `data/`
- [x] Loaded counts match SPEC section 3, and `make load` fails with a clear message if they do not
- [x] Running `make load` twice gives the same result
- [x] Each `cik` has one name, chosen by the rule in SPEC section 3. Rows with blank names are kept
- [x] `auditors.jsonl` is not loaded
- [x] The arms' database user cannot write (tested), and its queries stop after 30 seconds

## Comments

- 2026-12-28: Done. Notes for later tickets:
  - `src/load/normalise.py` is the one step that every engine loads from.
  - 2,604 of the 5,161 companies with insider links are not in `companies.jsonl`. They are loaded too, with no industry, so the `companies` table has 6,158 rows.
  - Insiders also get one name per ID, by the same rule as companies (latest non-blank name).
  - The "22 full names" in SPEC section 3 is the count when upper and lower case are ignored. With exact case it is 16.
  - Every new arms connection (`connect_arms`) starts with the 30-second limit and read-only mode. Inside one connection, Postgres still lets SQL change the time limit with `SET`. Ticket 04 must stop LLM-written SQL from doing that.
  - `name_normalized` in `subsidiaries.jsonl` is not loaded, because it is derived from the subsidiary name.
