# 09: Draft the text + links questions

**What to build:** The question set gains 24 text + links questions (20 test, 4 development). Code finds the candidate companies. Each candidate has a proposed yes or no for the topic, with evidence for the owner to check.

**Blocked by:** 07 (Lookup, totals and multi-hop questions with gold answers)

**Status:** ready-for-agent

- [ ] Candidates have 10-K text, are within 3 board hops of the start company, and do not include it. Each question has at least 2
- [ ] No two questions, test or development, have the same candidate group
- [ ] Topics are discussed by about 4 to 13 of the 17 possible companies. Cyber attacks are not used
- [ ] For each candidate, `questions.csv` shows the proposed yes or no and the supporting text or the search that found nothing
- [ ] Wording follows the rules in SPEC section 5
- [ ] No arm runs and no paid call is made
