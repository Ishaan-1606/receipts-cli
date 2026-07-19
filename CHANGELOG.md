<h1 align="center">CHANGELOG</h1>

<p align="center">
  <sub>All notable changes, one version at a time.</sub>
</p>

<br>

---

## `1.0.2` &mdash; 2026-07-19

> Patch release — two bugs found while running the full command gauntlet
> end-to-end on the published package.

### Fixes

- `ingest --tui` crashed with `AttributeError` whenever the secrets scan
  actually found something: the TUI's finding formatter referenced a field
  (`SecretFinding.rule`) that never existed. Clean scans were unaffected,
  which is exactly why it slipped through — the regression test now drives
  the real Textual worker against a fixture repo with a committed `.env`,
  `.venv`, and AWS key.
- The Gemini free-tier daily-quota error gave dead-end advice: it suggested
  a model id that does not exist (`gemini-3.5-flash-lite`) and never said
  *which* model's quota was exhausted. Chat and embeddings have separate
  daily quotas (embeddings: 1,000 requests/day — measured), so suggesting a
  chat-model swap when the embed quota died sent users down a dead end. The
  message now names the exhausted model and gives the right remedy per
  side: the evergreen `gemini-flash-lite-latest` alias for chat,
  `RECEIPTS_EMBED_PROVIDER=ollama` (with the re-ingest caveat) for
  embeddings.

---

## `1.0.1` &mdash; 2026-07-18

> Patch release — one real bug, found by using the published package.

### Fixes

- `receipts setup`'s Gemini branch never set `RECEIPTS_EMBED_PROVIDER`, so a
  project first ingested under Ollama and later switched to Gemini would hit
  `InvalidArgumentError` from ChromaDB on the next ingest (a collection is
  dimension-locked to whichever model first embedded into it — Ollama's
  `nomic-embed-text` is 768-dim, Gemini's embedding model is 3072-dim). The
  wizard now asks (default yes) whether to route embeddings through Ollama
  instead, mirroring the existing Anthropic-branch prompt.

---

## `1.0.0` &mdash; 2026-07-17

> Phases 8 through 23. Multi-repo, scale, remote sources, universal
> language coverage, a unified TUI, next-gen retrieval, and PDF resumes —
> on top of the 0.1.0 foundation.

### Model Answers &amp; Interview Prep

- AMA reveals a grounded, honest model answer after every round (honest
  reframe when no evidence exists) instead of just a pass/fail verdict
- Dossier upgraded to one model answer per question, not one per bullet
- Readiness tracking persists model answers via an additive DB migration

### Complete Slash-Command Palette

- `/check` `/setup` `/tui` `/export` `/ledger` `/dashboard` added to the
  interactive REPL &mdash; every CLI command now has a slash equivalent
- Fixed `/check` incorrectly fuzzy-matching into `/verify`
- Fixed a dead `--session` flag on `receipts ledger` that silently did
  nothing; added `TokenLedger.last_session_summary()`

### Scale Provisioning

- Ingest budget auto-scales to corpus size with importance allocation
  (parsed code over file excerpts, round-robin across directories) instead
  of a fixed cap spent in alphabetical order
- Incremental sync via content hashing: only new/changed artifacts are
  re-embedded on re-ingest &mdash; measured 249.6s cold to 4.7s warm (~53x)
  on a 376-artifact codebase
- Source-labelled, filterable retrieval closes a measured cross-source
  contamination gap (86% of claims picked up wrong-project evidence in a
  merged corpus; 0% with the filter)

### Remote Sources

- `receipts ingest <github-url>` gets a durable, URL-keyed knowledge base
  and a manifest of aliases usable anywhere a folder is accepted
- `GITHUB_TOKEN` support for private repos (never logged, scrubbed from
  every error message), `--branch`, `--full-history`
- `--jd-url` fetches a job description straight from a posting URL

### Universal Language Coverage

- Extraction parity for Java, Kotlin, Go, Rust, C, C++, C#, PHP, Ruby,
  Swift &mdash; tree-sitter grammar node types probe-verified against the
  installed parser (never guessed) plus a regex fallback for the Windows
  path where tree-sitter is disabled

### PDF &amp; Plain-Text Resumes

- `verify`, `ama`, `dossier`, and `score` accept `.pdf` and `.txt` resumes
  in addition to `.tex` &mdash; zero LLM cost, pure text extraction plus
  layout heuristics, measured at 85% claim-fidelity against a `.tex`
  ground truth
- Scanned/image PDFs are rejected with guidance, never guessed at

### TUI Hub

- One unified app for dashboard, readiness, and ledger screens with
  consistent keybindings and `--tui` deep links from each command
- New per-model token/cost breakdown on the ledger screen

### Next-Generation Retrieval

- Hybrid retrieval: a from-scratch BM25 lexical index fused with dense
  embeddings via reciprocal rank fusion, on by default &mdash; measured
  recall@5 improvement (8/11 to 11/11) with false-evidence chunks going
  *down*, not up
- A self-checking calibration gate measures whether any retrieval upgrade
  makes the tool more gullible before it ships. It already caught one:
  query-expansion/HyDE doubled the false-evidence rate (15 to 30 chunks)
  by generating fake supporting code and searching with it &mdash; that
  feature now ships disabled by default
- Contextual chunk enrichment, hierarchical corpus summaries, and an
  LLM reranker, all opt-in and independently toggleable

### Fixes

- MiKTeX-aware TeX compiler with platform-ordered fallbacks (pdflatex
  before latexmk on Windows, where latexmk needs Perl)
- Architecture-aware install failure messages for tree-sitter and chromadb
  on unsupported platforms, with concrete fix instructions per OS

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
