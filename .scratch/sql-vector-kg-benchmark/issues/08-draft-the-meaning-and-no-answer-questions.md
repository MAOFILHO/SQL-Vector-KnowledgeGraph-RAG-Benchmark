# 08: Draft the meaning and no-answer questions

**What to build:** The question set gains 24 meaning questions, each with a proposed gold answer and its evidence, and 24 no-answer questions, each with a record of how its absence was checked. Both have 20 test and 4 development questions.

**Blocked by:** 07 (Lookup, totals and multi-hop questions with gold answers)

**Status:** ready-for-agent

- [ ] Each meaning question has a proposed answer and the exact chunk IDs that support it, and is marked as waiting for owner review
- [ ] Each no-answer question lists the keywords searched in the tables and the 10-K text, and every match found
- [ ] No question is about auditors or jurisdiction
- [ ] Wording follows the rules in SPEC section 5
- [ ] `questions.csv` shows the evidence and matches, so the owner can review without opening other files
- [ ] No arm runs and no paid call is made
