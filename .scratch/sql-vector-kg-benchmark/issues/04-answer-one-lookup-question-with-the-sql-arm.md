# 04: Answer one lookup question with the sql arm

**What to build:** One command asks one lookup question through the `sql` arm with fake LLM responses. Real database queries run. The terminal shows the answer, correctness, time and fake tokens, and the attempt is saved.

**Blocked by:** 03 (Put the same text chunks in every engine)

**Status:** ready-for-agent

- [ ] The arm has the interface in SPEC section 10: answer, evidence IDs, abstained, tokens, database time and total time
- [ ] The question is a throwaway example. It never goes into the development or test questions
- [ ] At most 3 tool calls per question. A failed query returns its error text to the LLM and uses one call (both tested)
- [ ] The LLM client can be replaced with a fake one, and tests never call the real API
- [ ] Every attempt is saved. A restart skips attempts that are already saved (tested)
- [ ] Model, effort and prompts come from config, so all arms share them
