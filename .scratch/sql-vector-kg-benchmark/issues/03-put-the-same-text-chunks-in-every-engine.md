# 03: Put the same text chunks in every engine

**What to build:** The 10-K text is split once into chunks, and every engine gets the same chunk text and chunk IDs. Postgres and Neo4j get full-text search. The vector arm also gets each structured row as one plain sentence, with embeddings.

**Blocked by:** 02 (Load the same facts into Neo4j)

**Status:** resolved

- [x] Chunk IDs and text are identical in all stores (tested), and stay the same when loading is repeated
- [x] All 409 sections from 115 companies are covered. No chunk is longer than the embedding model can read
- [x] Every structured row in SPEC section 3 has one plain sentence in the vector store
- [x] Embeddings use the `all-MiniLM-L6-v2` copy in the dataset and run locally
- [x] Neo4j has a full-text index and no vector index
- [x] Load time and storage are saved per arm, for the build effort measure
- [x] Neo4j is read-only again at the end, and the write test from ticket 2 still passes

## Comments

- 2026-12-28: Done. Notes for later tickets:
  - 15,989 chunks, without overlap, at most 256 tokens each. ID: `<accession number>:<item code>:<position>`, such as `0000936468-22-000008:1A:0005`.
  - Each chunk starts with a line that names the company, form, filing date and section, the same in every engine. Without it, a chunk alone does not say which company it is about. Side effect: a word search for "risk factors" or a company name matches that line in every chunk of that section or company.
  - `sql`: table `chunks`; the full-text column is `search` (English). `kg`: `(Company)-[:HAS_CHUNK]->(Chunk)<-[:CONTAINS]-(Filing)`; the full-text index is `chunk_text` (English).
  - `vector`: its own database, `benchmark_vector`, table `passages`, opened with `connect_arms(config.postgres.vector_store)`. It holds the chunks and 89,361 sentences. IDs start with `company:`, `filing:`, `insider_link:` or `subsidiary:`; chunks keep their chunk ID.
  - There is no index on the embeddings. A search compares every row, so it never misses the closest ones, and takes about 50 ms.
  - The 2,604 companies known only from insider forms have no sentence of their own. They appear in the sentences of their insider links.
  - Build effort is in `results/build_effort.json`, replaced by each `make load`. The kg figures come from a temporary empty Neo4j, because a reloaded one keeps old space and looks about 2.5 times as large. Not included: splitting the text (shared), starting the engines and transaction logs. The vector time is mostly embedding, here on the GPU of an Apple M1, so it depends on the machine.
- 2026-12-28: Two changes asked for by the owner:
  - The two web addresses of filings are left out of every arm, so "same facts" has no exception.
  - `normalise.py` sets the four role fields from the relationship text, because the source fields are wrong on 845 rows. Directors on two or more boards: 1,817 before, 1,837 now. Largest director network: 1,193 before, 1,203 now. Lockheed Martin at 3 hops: 52 before, 53 now. The text + links figures (22, 17 and 87) and the three worked examples did not change.
  - The `relationship` text itself is loaded as it is in the source.
