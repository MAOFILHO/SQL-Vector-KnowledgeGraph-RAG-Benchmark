# 05: Add the vector and kg arms side by side

**What to build:** The same command shows three answers side by side, from `sql`, `vector` and `kg`, each using its own real database queries and fake LLM responses.

**Blocked by:** 04 (Answer one lookup question with the sql arm)

**Status:** ready-for-agent

- [ ] Each arm shows and saves its answer, correctness, time and fake tokens
- [ ] All arms use the same answer prompt, call limit, repair policy and 30-second query limit
- [ ] The schema descriptions are of similar length, and a test checks this
- [ ] No arm can write to its database
- [ ] Answers can cite chunk IDs or row evidence in the same format for every arm
