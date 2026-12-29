# 02: Load the same facts into Neo4j

**What to build:** `make up && make load` also fills Neo4j with the same companies, filings, insiders and subsidiaries as nodes and links, from the same normalised facts. After loading, the database is read-only.

**Blocked by:** 01 (Load the structured facts into Postgres)

**Status:** resolved

- [x] The Neo4j Community version is pinned exactly; ports are 7474 and 7687 from `config.yaml`
- [x] Counts match SPEC section 3 and the Postgres counts, including distinct insiders and companies
- [x] Amended forms do not create duplicate insiders or companies
- [x] After loading, `server.databases.read_only` is set for the database. Check the Neo4j documentation for how to apply it in the pinned Community version (it may need a restart)
- [x] A test tries to write after loading and passes only if Neo4j rejects the write
- [x] `make load` can be run again: it lifts read-only, reloads, and sets it back, even if the load fails
- [x] Arm queries stop after 30 seconds
- [x] Neo4j and Postgres run together within the 8 GB given to Colima

## Comments

- 2026-12-28: Done. Notes for later tickets:
  - Pinned image: `neo4j:2026.11.0-community`.
  - Nodes: `Company`, `Insider`, `Filing`, `Subsidiary`. Links: `(Insider)-[:INSIDER_OF]->(Company)`, one for each of the 76,260 rows, with `is_director` and the other fields on the link; `(Company)-[:FILED]->(Filing)`; `(Company)-[:HAS_SUBSIDIARY]->(Subsidiary)`; `(Filing)-[:LISTS]->(Subsidiary)`. Blank fields are left out.
  - Community reads `server.databases.read_only` only at startup, so `make load` restarts Neo4j twice. Neo4j also cannot create its database while read-only, so the very first `make up` starts it writable. Every later start is read-only.
  - Community has one user, an admin. The arms must connect with `arms_session`: its read access also blocks changes to users and passwords, which the read-only setting does not cover.
  - **The 30-second limit has a gap. Tickets 05 and 11 must handle it.** The server stops ordinary queries (tested). But some path searches do not check the stop signal while they run: a `SHORTEST` query whose end company was matched by name, not by `cik`, ran about 32 seconds under a 3-second limit. The code that runs the arms' queries needs its own cut-off too. With both companies matched by `cik`, the same search took 0.1 seconds.
  - Never pass a `timeout` with an arms query. It replaces the server's limit, and 0 means no limit.
  - Neo4j Community has one user database, so tests use their own containers (ports 7475, 7476, 7688, 7689) and remove them afterwards.
  - Memory in use after loading: about 1.3 GB for Neo4j and 0.1 GB for Postgres.
