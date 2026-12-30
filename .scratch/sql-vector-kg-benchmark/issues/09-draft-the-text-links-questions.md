# 09: Draft the text + links questions

**What to build:** The question set gains 24 text + links questions (20 test, 4 development). Code finds the candidate companies. Each candidate has a proposed yes or no for the topic, with evidence for the owner to check.

**Blocked by:** 07 (Lookup, totals and multi-hop questions with gold answers)

**Status:** resolved

- [x] Candidates have 10-K text, are within 3 board hops of the start company, and do not include it. Each question has at least 2
- [x] No two questions, test or development, have the same candidate group
- [x] Topics are discussed by about 4 to 13 of the 17 possible companies. Cyber attacks are not used
- [x] For each candidate, `questions.csv` shows the proposed yes or no and the supporting text or the search that found nothing
- [x] Wording follows the rules in SPEC section 5
- [x] No arm runs and no paid call is made

## Comments

- 2026-12-29: Done. No arm ran and no paid call was made. Notes for later tickets (no test question is quoted here):
  - **Where they are kept:** in `questions/dev.jsonl` and `questions/test.jsonl`, like the other hand-written questions. `make questions` finds the candidates again from the source files, checks every rule and writes `questions.csv`. If a rule is broken it saves nothing.
  - **What is checked by code:** the candidates are exactly the companies with 10-K text within 3 board hops; at least 2; both a yes and a no; no repeated group or topic; topic words in 4 to 13 of the 17 possible companies; no cyber attacks; no four words in a row copied from the text of the start company or a candidate.
  - **Topic range:** the 4 to 13 is a word count, as in SPEC. A review found topics whose words also matched unrelated things (such as "freight" in "freighter"). Those questions were replaced or their words corrected. The verdicts were read by hand, for the candidates only, not for all 17 companies.
  - **Ticket 10:** the column `candidate_companies` shows each company with its verdict: the exact passage for a yes; for a no, the reason, every match of `words_searched` and the 3 closest passages by meaning. To correct a verdict, edit its row in the `.jsonl` file. After a new no, or a new topic, run `uv run python -m src.gold.closest <question ID>`, read what it prints, write `why_no` and run `make questions`. That command prints the question, so tickets 11 to 16 must not run it on test questions.
  - **What a no means:** the word search and the closest passages were read, not the whole 10-K text of the company. The text has only some parts of each 10-K.
  - **Tickets 13 and 14:** `gold` holds the IDs of the companies with a yes, and `gold_in_words` their names. Changed on 2026-12-29: code scores these answers with an exact match of the list, as SPEC says.
