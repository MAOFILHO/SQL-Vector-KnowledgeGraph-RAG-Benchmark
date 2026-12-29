# 11: Give the sql and kg arms the same query templates

**What to build:** The `sql` and `kg` arms can both find a company, find a shortest director path, and list companies within a number of board hops, as well as writing their own queries. This is tested with fake LLM responses.

**Blocked by:** 10 (Owner reviews the questions)

**Status:** ready-for-agent

- [ ] `find_company`, `shortest_path` and `within_hops` exist for both arms with the same inputs, outputs and descriptions
- [ ] Both arms return equivalent results, checked against the gold code on examples that are not test questions. Different valid shortest paths are allowed
- [ ] Each template call counts as one of the 3 tool calls
- [ ] Templates respect read-only access and the 30-second limit
- [ ] Neo4j's warnings about unknown labels, relationship types and property keys (codes 01N50, 01N51 and 01N52) still reach the LLM with the query result, and the query counts as a normal call, the same as a SQL error (built in ticket 05)
- [ ] Schema descriptions are still of similar length
- [ ] Test questions stay hidden: nothing in this ticket opens, prints or searches `questions/test.jsonl`, its gold answers, or the test rows of `questions.csv`. Only `questions/dev.jsonl` is used
