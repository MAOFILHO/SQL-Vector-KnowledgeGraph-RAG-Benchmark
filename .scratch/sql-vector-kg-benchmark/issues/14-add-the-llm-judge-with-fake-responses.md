# 14: Add the LLM judge with fake responses

**What to build:** Meaning answers can be scored by an LLM judge through the Message Batches API. It is built and tested with fake responses; the first paid judge calls happen in ticket 16.

**Blocked by:** 06 (Track spending and stop at the limit), 13 (Score development answers with code)

**Status:** resolved

- [x] The judge sees only the question, the gold answer, the arm's answer and the text of the cited evidence (tested). For meaning questions it also sees the "must include" and "optional" lists and the passage that proves the gold answer
- [x] For meaning questions, the judge accepts an answer that has every "must include" point, in any wording, and nothing that contradicts the passage. Missing optional details never make an answer wrong. A point can say "at least two of" or "either one is enough", and the judge must follow that (the prompt says this, and a test checks that both lists and the passage are sent)
- [x] For every correct meaning answer, the judge also records whether the passages that the arm cited really support it. An answer with no cited passage, or with passages that do not support it, stays correct but has no proof (tested)
- [x] The judge scores meaning questions only. Code scores all other types, including text + links
- [x] It uses `judge_model` from config and always runs in batches
- [x] A batch is sent only if its highest possible cost fits in what is left
- [x] Verdicts are saved. A restart collects a batch already sent and does not pay for it again (tested)
- [x] The judge can run on a first batch of 10 and then stop
- [x] The judge does not see which arm wrote an answer
- [x] A sheet for the owner to score 30 answers by hand can be produced, picked at random with a fixed seed. It shows neither the judge's verdicts nor the name of the arm (tested)
- [x] Answers written to check the judge can be added and judged. They are clearly labelled in the saved file and never count in any arm's score (tested)
- [x] The judge check reports how many of the 30 agree, how often the judge accepted a wrong answer, and how often it rejected a right one (tested)
- [x] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used

## Comments

- 2026-12-29: Done, with a pretend judge and no paid calls. Notes for ticket 16:
  - `make judge` is always free. It makes 32 pretend answers, judges them, and writes a sheet with 30 of them. `make judge-check` compares the pretend judge with the scores in that sheet.
  - The paid way, after the owner's yes, where N is the tuning round with the final answers: `uv run python -m src.judge --paid --round N --calls 10`, then the same without `--calls 10`. It shows the real cost per answer and the new total estimate. The real judge has never been called.
  - `--sheet --round N` writes the sheet to `results/judge-check/tuning-round-N.csv`. The owner writes "right" or "wrong" in it. It never overwrites a sheet.
  - `--check --round N` shows the check and then the full development score, with meaning included. It shows nothing until all 30 answers are scored. `src.tune --score` still says "not scored" for meaning, so that it cannot give the judge's scores away early. The verdict file does hold them: the owner should not open it before the sheet is complete.
  - Wrong answers written for the check go in `results/judge-check/tuning-round-N-written.jsonl`, one line each: `{"question_id": "dev-meaning-01", "answer": "...", "evidence_ids": []}`. All of them must really be wrong. Then run the paid command again: it judges only the new ones.
  - A change of the judge's prompt, model or effort in `config.yaml` asks for all verdicts again, and pays for them again. The owner's scores stay valid.
  - Choices that the spec does not make: at most 8,000 output tokens per verdict; at most 40 answers in one batch, so that the highest cost of a batch fits in the money left; at most 20 cited passages per answer, because the judge must never get a full document.
  - "Not in the data" answers are judged too, because the plan counts 32 judged answers. They are easy to judge, so many of them would make the judge look better than it is. In an arm's score they count as "abstained".
  - `--calls 10` counts per run. Running the same command again after the first 10 are judged sends 10 more, so wait for the owner's yes first.
  - If the connection is lost while a batch is being sent, the next run looks for it at Anthropic and collects it. If it is not listed, the run stops, and the highest possible cost stays in the total. `--send-again` sends the answers once more: only after the owner's yes.
  - A verdict that is paid for but cannot be used, for example because it was cut off, is reported. The next paid run asks for it again and pays again.
