# 02: Load the same facts into Neo4j

**What to build:** `make up && make load` also fills Neo4j with the same companies, filings, insiders and subsidiaries as nodes and links, from the same normalised facts. After loading, the database is read-only.

**Blocked by:** 01 (Load the structured facts into Postgres)

**Status:** ready-for-agent

- [ ] The Neo4j Community version is pinned exactly; ports are 7474 and 7687 from `config.yaml`
- [ ] Counts match SPEC section 3 and the Postgres counts, including distinct insiders and companies
- [ ] Amended forms do not create duplicate insiders or companies
- [ ] After loading, `server.databases.read_only` is set for the database. Check the Neo4j documentation for how to apply it in the pinned Community version (it may need a restart)
- [ ] A test tries to write after loading and passes only if Neo4j rejects the write
- [ ] `make load` can be run again: it lifts read-only, reloads, and sets it back, even if the load fails
- [ ] Arm queries stop after 30 seconds
- [ ] Neo4j and Postgres run together within the 8 GB given to Colima
