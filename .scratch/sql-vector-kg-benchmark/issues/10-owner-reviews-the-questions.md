# 10: Owner reviews the questions

**What to build:** The owner reviews `questions.csv` and approves the gold answers that code cannot decide. After this, the questions are fixed.

**Blocked by:** 08 (Draft the meaning and no-answer questions), 09 (Draft the text + links questions)

**Status:** ready-for-human

- [ ] The owner approves or corrects all 24 meaning questions
- [ ] The owner approves or corrects all 24 text + links questions, including each topic
- [ ] The owner looks at every keyword match for the no-answer questions and confirms that the answer is absent
- [ ] Corrections are applied, and the counts and rules in SPEC section 5 still hold: 140 test and 24 development questions
- [ ] The approved questions are committed before any arm runs on them
- [ ] Comments on this ticket do not quote test questions or their answers, because later tuning work may read this file
