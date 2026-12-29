# 03: Put the same text chunks in every engine

**What to build:** The 10-K text is split once into chunks, and every engine gets the same chunk text and chunk IDs. Postgres and Neo4j get full-text search. The vector arm also gets each structured row as one plain sentence, with embeddings.

**Blocked by:** 02 (Load the same facts into Neo4j)

**Status:** ready-for-agent

- [ ] Chunk IDs and text are identical in all stores (tested), and stay the same when loading is repeated
- [ ] All 409 sections from 115 companies are covered. No chunk is longer than the embedding model can read
- [ ] Every structured row in SPEC section 3 has one plain sentence in the vector store
- [ ] Embeddings use the `all-MiniLM-L6-v2` copy in the dataset and run locally
- [ ] Neo4j has a full-text index and no vector index
- [ ] Load time and storage are saved per arm, for the build effort measure
- [ ] Neo4j is read-only again at the end, and the write test from ticket 2 still passes
