# 06: Track spending and stop at the limit

**What to build:** Every paid call adds its cost to one saved project total. Paid calls stop at the limit in config ($10). `make estimate` shows the expected cost. This is all tested with fake responses; no paid call is made.

**Blocked by:** 04 (Answer one lookup question with the sql arm)

**Status:** ready-for-agent

- [ ] The total covers tuning, the test run and the judge, for all arms, and survives restarts
- [ ] No paid call starts if its highest possible cost does not fit in what is left (tested)
- [ ] Before a batch is sent, its highest possible cost is checked and reserved. The real cost replaces the reservation afterwards
- [ ] Costs include thinking tokens as output, the batch discount, and the higher price for prompts over 100,000 tokens
- [ ] The key is read only from `BENCH_ANTHROPIC_API_KEY` in `.env` and passed explicitly. If it is missing, the program stops, even when `ANTHROPIC_API_KEY` is set (tested)
- [ ] All four arms run on one question and repeat before the next one starts, so that if spending stops the run, every arm has answered the same questions. Such a group starts only if the highest possible cost of all its unsaved attempts fits in what is left (tested)
- [ ] Before a paid run starts, its estimated cost is compared with the money left. If it does not fit, the program stops and asks the owner (tested)
- [ ] `make estimate` shows money spent, money left and the expected cost of each remaining part. It uses question counts from config, so it never opens the test questions
- [ ] Paid runs can stop after a set number of calls and report the real cost per call
