# 01: Load the structured facts into Postgres

**What to build:** `make up && make load` starts Postgres and fills it with companies, filings, insider links and subsidiaries, then prints the counts next to the expected ones. This ticket also sets up the project: pinned Python, config, containers, and one normalising step that every engine loads from.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] uv pins Python 3.12 for this project. The Homebrew Python is not changed
- [ ] Postgres uses the image and port in SPEC section 4; ports come from `config.yaml`, never 5432 or 5433
- [ ] Setup downloads the dataset at the pinned commit if it is missing, and never changes an existing `data/`
- [ ] Loaded counts match SPEC section 3, and `make load` fails with a clear message if they do not
- [ ] Running `make load` twice gives the same result
- [ ] Each `cik` has one name, chosen by the rule in SPEC section 3. Rows with blank names are kept
- [ ] `auditors.jsonl` is not loaded
- [ ] The arms' database user cannot write (tested), and its queries stop after 30 seconds
