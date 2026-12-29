## Project rules

- SPEC.md at the repo root is the source of truth. Read it before any work. Do not copy it into .scratch/.
- references/ and data/ are read-only inputs and are gitignored.
- Do not copy code from references/vector-vs-graph-rag. It has no licence.
- Stop and ask me before the first paid LLM call in any milestone, and again before milestone 5. Show the estimated cost each time.
- The $25 limit in SPEC.md is a total for the whole project, not per run. Build the spend tracking and the hard stop before the first paid LLM call.
- Report to me in plain language: what changed, and what it means for the user.

## Agent skills

### Issue tracker

Issues and specs are local markdown files under `.scratch/<feature-slug>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles, recorded as a `Status:` line in each issue file. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
