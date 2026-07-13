<h1 align="center">CHANGELOG</h1>

<p align="center">
  <sub>All notable changes, one version at a time.</sub>
</p>

<br>

---

## `0.1.0` &mdash; 2026-07-08

> The one that ships everything.

### Ingest Pipeline

- Tree-style codebase scanner respecting `.gitignore`
- Git URL support &mdash; clone remote repos, scan, clean up
- Pre-embedding secrets detection (named patterns + Shannon entropy) with
  automatic redaction
- Tree-sitter artifact extraction (functions, classes) with configurable
  token budget

### Resume Parsing

- LaTeX `.tex` parser supporting rendercv and common resume templates
- Claim extractor: percentages, counts, latency figures, technology names

### Verification Engine

- ChromaDB-backed knowledge base with cosine similarity search
- Three-tier classification: **Verified** / **Plausible** / **Unsupported**
- Hard rule: no evidence past distance threshold = Unsupported, no LLM call
- Honest rewriter: rewrites weak bullets using only what the code can justify
- Keyword gap analysis: job description vs resume vs codebase

### Terminal UI

- Full-screen Textual app: file tree, claims table, rewrites diff, LLM log
- Live token counter and status bar
- Background verification with thread-safe UI updates

### Mock Interview

- `ama` command: weighted Q&A loop targeting weak claims
- Follow-up questions, per-bullet assessment, final summary

### Provider Abstraction (BYOK)

- **Ollama** &mdash; default, local, free, no key needed
- **Gemini** &mdash; free-tier Google AI Studio key
- **Anthropic** &mdash; paid BYOK adapter (optional dependency)
- **OpenAI** &mdash; paid BYOK adapter (optional dependency)
- Fake provider for fully offline, deterministic testing

### Token Ledger

- SQLite-backed per-session and lifetime token/cost tracking
- Pricing table: $/1K-token rates per provider and model
- `receipts ledger` CLI command for usage summaries

### Infrastructure

- `uv`-managed project with ruff + black pre-commit hooks
- 136 tests, zero network access, zero Ollama dependency
- CI: GitHub Actions on Ubuntu + Windows, Python 3.10 + 3.12
- Publishing: trusted publishing (OIDC) to PyPI on tag push
- MIT License
