# 22: Write the README and test a fresh clone

**What to build:** Someone else can clone the repo, follow the README, and get the same tables with one command and no API key.

**Blocked by:** 21 (Write the report and decision table)

**Status:** resolved

- [x] The README explains the question, the main result, the limits and how to re-run it
- [x] In a fresh clone, one command reproduces the results tables from the saved answers, with no LLM calls and identical numbers
- [x] The saved answers, verdicts and speed results needed for this are committed. The SEC dataset is not; setup downloads it
- [x] No key, personal path or private detail is in the committed files
- [x] The README explains how to repeat the paid runs, and what they cost

## Comments

- 2026-12-31: finished. The owner chose the MIT licence. In a fresh clone without a key, `make score` downloads the dataset, prints the same numbers, and `make report` leaves `REPORT.md` unchanged. Before this ticket it failed there, because nothing downloaded the dataset. No paid call was made.
- 2026-12-31: check of all files and the whole git history: no key, no personal path, and no line of 30 characters or more shared with the code of the reference projects, the dataset or the two earlier speed scripts. The commits do hold the owner's own email address as their author. Changing that means rewriting the history, and with it the freeze commit that SPEC.md names, so it is the owner's decision before the repo becomes public.
- 2026-12-31: the README commands need this branch in `main`, because `git clone` gives `main`.
