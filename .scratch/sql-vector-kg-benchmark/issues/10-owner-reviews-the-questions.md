# 10: Owner reviews the questions

**What to build:** The owner reviews `questions.csv` and approves the gold answers that code cannot decide. After this, the questions are fixed.

**Blocked by:** 08 (Draft the meaning and no-answer questions), 09 (Draft the text + links questions)

**Status:** resolved

- [x] The owner approves or corrects all 28 meaning questions (20 test, 8 development)
- [x] The owner approves or corrects all 24 text + links questions, including each topic
- [x] The owner looks at every keyword match for the no-answer questions and confirms that the answer is absent
- [x] Corrections are applied, and the counts and rules in SPEC section 5 still hold: 140 test and 28 development questions
- [x] The approved questions are committed before any arm runs on them
- [x] Comments on this ticket do not quote test questions or their answers, because later tuning work may read this file

## Comments

- 2026-12-29: The column `owner_review` in `questions.csv` shows the state of each question: approved, fixed and waiting, or waiting. Rules that the owner added during the review:
  - **Meaning questions:** the owner approves the "must include" and "optional" split together with the answer (see SPEC section 5).
  - **Text + links questions:** for every company with a "no", also look for broader statements that could include the topic, such as "acts of nature" for earthquakes. If there is one, change the question so that the company must name the topic itself, or replace the question, and tell the owner each time.
- 2026-12-29: The owner added 4 development meaning questions (`dev-meaning-05` to `-08`), so that the judge check in ticket 16 has 30 different answers. Their companies are in no other question. SPEC sections 5, 6 and 9 have the new counts and costs.
- 2026-12-29: The review is finished. The owner approved all 76 hand-written questions: 28 meaning, 24 no-answer and 24 text + links. 29 of them had their question, answer or proof changed during the review, 4 were added and none was replaced. For the no-answer questions, the owner approved from a short summary of the matches of each question. `make questions` and `make test` pass.
