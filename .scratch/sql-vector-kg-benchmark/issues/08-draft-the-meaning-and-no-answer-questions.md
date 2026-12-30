# 08: Draft the meaning and no-answer questions

**What to build:** The question set gains 24 meaning questions, each with a proposed gold answer and its evidence, and 24 no-answer questions, each with a record of how its absence was checked. Both have 20 test and 4 development questions.

**Blocked by:** 07 (Lookup, totals and multi-hop questions with gold answers)

**Status:** resolved

- [x] Each meaning question has a proposed answer and the exact chunk IDs that support it, and is marked as waiting for owner review
- [x] Each no-answer question lists the keywords searched in the tables and the 10-K text, and every match found
- [x] No question is about auditors or jurisdiction
- [x] Wording follows the rules in SPEC section 5
- [x] `questions.csv` shows the evidence and matches, so the owner can review without opening other files
- [x] No arm runs and no paid call is made

## Comments

- 2026-12-29: Done. No arm ran and no paid call was made. Notes for later tickets:
  - **Where they are kept:** the hand-written questions live only in `questions/dev.jsonl` and `questions/test.jsonl`. `make questions` keeps them, checks them again and writes `questions.csv`. If a rule is broken it saves nothing and names the question ID only, never its text.
  - **Ticket 10:** `questions.csv` shows the exact passage and its chunk IDs, or the search words, the places searched, every match and why no match is an answer. To correct a question, edit its row in the `.jsonl` file and run `make questions`. To approve it, change `owner_review` in that row; the value is kept.
  - **What a search covers:** every table row and 10-K chunk about the company or person, and every other row and chunk that names it. It finds words that start with a search word. It cannot find an answer in quite different words, so the owner's look still matters.
  - Each company or person is in only one of these 48 questions. No question shares four words in a row with the 10-K text of its company, apart from the company's name.
  - **Tickets 13 and 14:** `gold` is empty for both types. For meaning questions the approved answer is in `gold_in_words` and the supporting chunks are in `evidence`. For no-answer questions only an abstention is correct.
  - **Ticket 09:** `save_questions` keeps rows of any other type, and `complete` in `src/gold/written.py` leaves them as they are.
- 2026-12-29: Added a second check of all 24 no-answer questions, by meaning instead of by word. No question had an answer, so none was replaced.
  - **How:** the local embedding model compared each question with every chunk of the company's own 10-K text, or with all 10-K text if it has none. The 10 closest passages were read. The search runs in memory, without a database or an arm. The company header line of a chunk is left out of the comparison.
  - **An extra search:** for the 13 questions about companies with 10-K text, the name often pulled in general passages about the company. So these were searched again without the name, and the new passages were read too. No answer was found. This extra search is not saved.
  - **What is saved:** `questions.csv` shows the number of chunks searched, the 3 closest passages and the verdict.
  - **Ticket 10:** if a no-answer question is changed or replaced, run `uv run python -m src.gold.closest <question ID>`, read the 10 passages it prints, write `closest_verdict` in the row and run `make questions`. That command refuses a question without a verdict, or with passages found for an earlier wording. It prints the question, so tickets 11 to 16 must not run it on test questions.
- 2026-12-29: The development set now has 8 meaning questions instead of 4. See ticket 10.
