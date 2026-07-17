# Receipts — Resume Claim Verifier & Codebase-Grounded Interview Prep CLI

## What this project is

Receipts is a terminal application. You point it at a codebase (a local folder or a
git URL) and a resume written in `.tex`. It reads the code, reads the resume, and
tells you — bullet by bullet — whether the code actually backs up the claim. Weak
bullets get an honest rewrite. There's also a mock-interview mode that quizzes you
harder on whatever it found weak.

This is being built to be shipped as a real, working PyPI package and shown
publicly, so correctness and honesty in what the tool reports matter more than how
impressive it looks. I need to be able to explain every part of this out loud in an
interview, so keep things simple enough that I actually can.

## Important — how I will actually be running and testing this

**I do not have paid API access and will not be adding any paid credits.** All local
development, testing, and demoing will be done with:

1. **Ollama**, running locally on my machine, as the default/primary provider for
   everything — chat completions and embeddings.
2. **Google Gemini API**, using a free-tier API key from Google AI Studio, as the
   secondary/fallback provider I'll use when I want to compare quality or need a
   stronger model than what I can run locally.

Because of this: **build and test everything against Ollama and Gemini first.**
Anthropic and OpenAI support should still exist in the code (the whole point of
this tool is that end users bring their own key to whichever provider they prefer —
that's the product's BYOK pitch), but treat them as adapters that follow the same
interface as Ollama/Gemini, not as the ones you build or test against by default.
Never write a code path, default config value, or test fixture that assumes an
Anthropic or OpenAI key is present. If you're not sure whether something needs a
paid key, ask me before assuming — do not guess and do not silently fall back to a
paid provider.

## Ground rules — read these before writing any code

1. **Do not guess API details you're not sure about.** If you're not certain about a
   library's exact method name, parameter, or return shape (this applies especially
   to the Ollama Python client, the `google-genai` / Gemini SDK, ChromaDB, and
   tree-sitter's Python bindings, since APIs across these change often), say so
   explicitly and either check the installed package's actual source/docstrings on
   my machine, check the official docs, or write a tiny throwaway test script to
   confirm the real behavior before building on top of it. A wrong assumption here
   wastes my time far more than a pause to verify does.
2. **True BYOK, no bundled keys, ever.** Nothing in this repo should contain a real
   API key, and no default config should silently work "out of the box" against a
   paid API. Config is via env vars or a local `.env` file (never committed).
3. **Never fabricate a verification result.** If the knowledge base has no evidence
   for a resume claim, the tool must say "Unsupported" — never let the model talk
   itself into justifying a claim it can't actually find support for. This is the
   entire point of the project; a false "Verified" defeats it completely.
4. **Every LLM call is metered and logged**, token counts and an estimated cost,
   even when the provider is Ollama (cost = $0, but log it anyway for consistency
   and so the ledger code path is exercised identically across providers).
5. **Local-first and private by default.** Code and resume content get embedded and
   stored on disk locally (Chroma). Nothing goes to any LLM provider except the one
   I've explicitly configured, and only the minimum content actually needed for
   that specific call.
6. **Everything must be testable without a live model.** Use a small fake/mock
   provider in tests for the guard logic, the parsers, and the ledger, so the test
   suite runs with zero network access and zero dependency on Ollama being up.
7. **Security hygiene is a real feature, not a checkbox.** Before any repo content
   is embedded or sent to a provider, scan it for likely secrets (API keys, `.env`
   file contents, private keys, tokens) and flag/redact them — including calling
   out a committed `.venv` or `.env` file as a specific warning, since that's a real
   and common mistake worth catching.

## Architecture

```
receipts/
  cli.py                  — Typer entrypoint: ingest, verify, ama, ledger subcommands
  tui/
    app.py                — Textual App: panelled layout, streaming views, diff view
    ama_app.py            — Textual chat-style TUI for mock interview mode
    widgets/               status bar (live token/cost), tree view, chat pane
  ingest/
    scanner.py            — tree-style structural scan of a local folder
    git_source.py         — clone a remote repo to a temp dir (GitPython)
    artifact_extractor.py — tree-sitter (Linux/macOS) + regex fallback (Windows)
                              extraction of key code artifacts, within a token budget
    secrets_scanner.py    — pre-embedding secrets/entropy scan + warning report
  resume/
    tex_parser.py         — parse .tex resume source into structured bullets
                              (section, project, raw text, any numeric claim)
    claim_extractor.py    — pull quantifiable/technical claims out of each bullet
                              with --section filtering support
  verify/
    kb.py                 — Chroma-backed vector store over ingested code content
    verifier.py           — for each claim: search KB, classify
                              Verified / Plausible / Unsupported, attach evidence
    router.py             — [Phase 15] multi-repo routing: map entries to their
                              own KBs; skills claims search across all of them
    rewriter.py           — propose an honest, stronger rewrite for weak bullets
    keyword_gap.py        — optional JD input → missing-keyword report grounded in
                              what the code can actually justify
  ama/
    interviewer.py        — mock-interview loop, weighted toward flagged-weak
                              bullets, with natural follow-up questions
  ats/                     — [Phase 10] ATS scoring & comparison engine
    scorer.py             — text-based ATS scoring (keyword, verb, quantification)
    comparator.py         — before/after delta report with per-dimension breakdown
    stats.py              — bootstrap/t-test confidence intervals on improvement
  rewrite/                 — [Phase 9] surgical TeX rewriting pipeline
    tex_rewriter.py       — copy .tex, replace only target project bullets
    compiler.py           — pdflatex/latexmk compilation if toolchain available
  interactive/             — [Phase 11] slash-command UX layer
    repl.py               — prompt_toolkit or Textual REPL for /ingest, /ama, etc.
  mine/                    — [Phase 12] evidence mining (no LLM)
    code_metrics.py       — count routes, models, components, tests, migrations
    git_evidence.py       — commit timespan, contributor count, merge history
  prep/                    — [Phase 14] interview-prep artifacts
    dossier.py            — defense dossier export (verdicts + evidence + drills)
    readiness.py          — AMA session persistence + per-section readiness score
  llm/
    provider.py           — abstract Provider class (complete, embed)
    token_estimate.py     — chars/4 heuristic (tiktoken disabled on Windows)
    ollama_provider.py    — PRIMARY — local, free, no key needed
    gemini_provider.py    — SECONDARY — free-tier API key from Google AI Studio
    anthropic_provider.py — supported for end users, not used in my own testing
    openai_provider.py    — supported for end users, not used in my own testing
    factory.py            — reads config, returns the active provider; no tool
                              code ever imports a concrete provider directly
  ledger/
    token_ledger.py        — SQLite-backed token/cost log, per-session + lifetime
    pricing_table.py        — $/1K-token table per provider/model (Ollama = 0)
  config.py                 — BYOK key config (env vars / local .env, never
                              committed, never hardcoded)
```

## LLM provider abstraction — build this first

```python
# llm/provider.py
from abc import ABC, abstractmethod

class LLMProvider(ABC):
    @abstractmethod
    def complete(self, system: str, user: str, *, json_mode: bool = False) -> "CompletionResult":
        """Returns response text plus token usage (input/output) for the ledger."""
        ...

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        ...
```

- `ollama_provider.py` — talks to `http://localhost:11434` by default (make this
  configurable). Confirm the actual Ollama Python client's current method names
  against the installed package before writing this — do not assume from memory.
  Suggested default chat model: a small strong local model good at code/SQL
  reasoning (confirm what I actually have pulled locally rather than assuming a
  specific tag exists). Suggested embedding model: a local embedding model
  available in Ollama's library. Ollama doesn't reliably report token counts, so
  estimate using `tiktoken` (`cl100k_base` is a reasonable approximation) and label
  it clearly in the ledger as an estimate, not a measured value.
- `gemini_provider.py` — reads the key from a `GEMINI_API_KEY` env var, never
  hardcoded. Confirm the current official Google GenAI Python SDK's package name
  and call signature against its installed version/docs before writing this —
  Google has renamed this SDK before, so don't assume the import path from memory.
  Use its reported usage metadata for real token counts when available.
- `anthropic_provider.py` / `openai_provider.py` — build these against each
  provider's official SDK, using real reported token usage. These exist for BYOK
  end users; they are not what I'll be testing with day to day.
- `factory.py` reads `RECEIPTS_PROVIDER` (`ollama` | `gemini` | `anthropic` |
  `openai`), **defaulting to `ollama`**. If nothing is configured and Ollama isn't
  reachable, fail with a clear, friendly error message telling the user exactly
  what to do next (start Ollama, or set `RECEIPTS_PROVIDER=gemini` and
  `GEMINI_API_KEY=...`) — never silently fall back to a different provider than
  the one configured.

## Build order — work through these phases, do not skip ahead

**Phase 0 — scaffold**
- Repo structure above, `pyproject.toml` (hatchling backend), `.env.example` with
  every variable documented and safe local defaults, ruff + black pre-commit,
  `tests/` using a fake in-memory provider so CI needs no network access.
- Provider abstraction + Ollama provider + Gemini provider, with a
  `tests/test_provider_contract.py` that runs against the fake provider.
- **End of Phase 0 deliverable: write `SETUP.md`** (see the dedicated section
  below) — do this now while the setup steps are fresh, then keep it updated at
  the end of every later phase that changes how the project is installed or run.

**Phase 1 — ingest pipeline**
- `scanner.py` (tree-style walk respecting `.gitignore`), `git_source.py`
  (clone-to-temp), `secrets_scanner.py` (always runs first, before anything else
  touches the content), `artifact_extractor.py` using tree-sitter with a token
  budget parameter.
- Unit tests: a fixture repo with a fake `.env` and `.venv` committed, confirming
  the secrets scanner flags both.

**Phase 2 — knowledge base**
- Chroma-backed `kb.py`: chunk extracted artifacts, embed via the active provider,
  store with metadata (file path, artifact type).

**Phase 3 — resume parsing & claim extraction**
- `tex_parser.py`: parse a `.tex` source, starting from the common
  `\resumeItem{...}` / `\resumeSubheading{...}` macro family used by most student
  LaTeX resume templates — but make the macro set configurable, since templates
  differ. Ask me for a snippet of my actual resume's macros if you're unsure rather
  than guessing a structure.
- `claim_extractor.py`: identify numeric claims (%, latency, counts, "reduced by",
  "improved by") and technology/tool claims per bullet.

**Phase 4 — verification & rewrite (the centerpiece — get this right)**
- `verifier.py`: for each claim, query the KB, require the model to cite the
  specific evidence chunk it used, and classify Verified / Plausible / Unsupported.
  If nothing is retrieved above a similarity threshold, classify Unsupported
  directly — don't ask the model to rationalize a claim with no evidence behind it.
- `rewriter.py`: propose a rewrite for weak bullets that is only ever as strong as
  what the KB can actually support — never invent a new unverifiable number.
- `keyword_gap.py`: optional pasted JD → missing-keyword report grounded in what
  the code can justify.

**Phase 5 — Textual TUI**
- Migrate CLI flows into a Textual app: file/tree pane, streaming chat pane, a
  diff view for original-vs-rewritten bullets, a persistent status bar showing
  live token count and running session cost.

**Phase 6 — AMA / mock-interview mode**
- `interviewer.py`: an interview loop that weights questions toward
  Plausible/Unsupported bullets, asks natural follow-ups based on my answers, and
  ends with a short summary of what held up and what didn't.

**Phase 7 — packaging & release**
- Finalize `pyproject.toml` for PyPI, a `twine` upload flow, a GitHub Actions
  publish-on-tag workflow, README with an architecture diagram and a recorded
  terminal demo, `CHANGELOG.md`. Update `SETUP.md` to match the final install path
  (`pip install receipts-cli` or similar) once it's actually published.

---

## Phase 8+ — feature expansion (the product moat)

Everything above (phases 0–7) is the working MVP. What follows turns Receipts from
a functional CLI into something defensible — a closed-source product with real
differentiation that generic AI tools cannot replicate because they don't have the
codebase context.

**Phase 8 — section-agnostic verification & AMA**
- The verify and AMA pipelines currently work best on project/technical sections
  where code evidence exists. Extend them to handle non-code sections gracefully:
  - **Education**: claims like "GPA 3.8", "Dean's List", "coursework in distributed
    systems" — these are unprovable from code. The verifier should classify them as
    `plausible` (never `verified` or `unsupported`) and the AMA should still drill
    the candidate on coursework knowledge ("explain CAP theorem if you studied
    distributed systems").
  - **Work Experience**: similar to projects but the codebase may not exist. AMA
    should focus on behavioral/STAR-format questions grounded in the bullet text.
    The verifier should flag these as `plausible` with a note: "no codebase provided
    for this role."
  - **Skills / Certifications**: cross-reference skill claims against what actually
    appears in the ingested codebase (e.g., if resume says "Docker" but no
    Dockerfile or docker-compose exists, flag it).
  - **Extracurriculars / Leadership**: AMA-only, behavioral interview questions.
- The `--section` filter already exists. This phase makes every section type produce
  *useful* output instead of empty or misleading results.
- Sanity-test every resume section type through the TUI to confirm nothing crashes
  or produces garbage.

**Phase 9 — ATS-optimized rewriting & TeX generation**
- This is the killer feature. Two sub-pieces:

  **9A — intelligent bullet rewriting pipeline**
  - Given a verified claim + its KB evidence + an optional job description, generate
    a rewritten bullet that is:
    - Quantified where the code supports it (e.g., if the code shows 30+ theme
      presets, the bullet should say "30+" not "many").
    - Action-verb-first (engineered, architected, optimized, reduced, etc.).
    - ATS-keyword-dense without being stuffable garbage.
    - Never stronger than what the evidence supports — the same honesty constraint
      as the verifier. A rewrite that inflates is worse than the original.
  - Present original vs. rewritten side-by-side with a diff view.

  **9B — TeX file generation**
  - Copy the original `.tex` file verbatim.
  - Surgically replace only the bullet points for the project(s) in question —
    preserve all formatting, macros, headers, education, work experience, everything
    else untouched.
  - The modified `.tex` must compile cleanly. Run a compilation check if `pdflatex`
    / `latexmk` is available on the system.
  - If a TeX toolchain is installed, compile to PDF automatically. If not, provide
    the `.tex` and tell the user to compile it (or use Overleaf).
  - Output: `resume_original.tex`, `resume_optimized.tex`, and optionally
    `resume_optimized.pdf`.

**Phase 10 — ATS scoring & comparison engine**
- Build or integrate an ATS scoring pipeline that evaluates a resume against a job
  description. This is the statistical validation layer.

  **10A — ATS scorer**
  - Text-only (no multimodal) to keep costs at zero/minimal. Parse the `.tex` or
    the raw text, not a PDF image.
  - Scoring dimensions (each 0–100, weighted into a composite):
    - **Keyword match**: TF-IDF or BM25 overlap between JD and resume.
    - **Action verb strength**: score the verb quality per bullet.
    - **Quantification density**: % of bullets containing a measurable number.
    - **Section completeness**: does the resume have all expected sections for the
      role type?
    - **Brevity & formatting**: bullet length distribution, page count estimate.
  - Open-source options to evaluate: `pyresparser`, `resume-parser`, or build a
    lightweight scorer from scratch using spaCy + sklearn. Prefer building from
    scratch — it's more defensible as IP and avoids dependency on unmaintained
    packages.
  - The scorer must work on `.tex` input directly (strip LaTeX macros → plain text
    → score). PDF path is secondary.

  **10B — before/after comparison**
  - Score the original resume against the JD.
  - Score the rewritten resume against the same JD.
  - Present a side-by-side comparison: per-dimension scores, composite delta,
    specific bullets that improved and by how much.
  - If the rewrite scored *worse* on any dimension, flag it and explain why.
  - Let the user iterate: accept, reject individual bullet changes, or ask for
    another rewrite pass with different constraints.

  **10C — statistical validation (stretch)**
  - Over multiple rewrite iterations, track score trajectories.
  - Compute a confidence interval on the improvement (bootstrap or simple t-test
    over per-bullet deltas).
  - Produce a one-page report: "Your resume improved by X ± Y points on keyword
    match, Z ± W on quantification density."
  - This is the research-paper hook — measurable, reproducible improvement.

**Phase 11 — slash-command UX & interactive wizard**
- Add slash-command aliases for every subcommand, designed for users who don't want
  to memorize CLI flags:
  - `/ingest` → interactive prompt for source path, auto-detects if Ollama is
    running, walks the user through first-time setup if needed.
  - `/verify` → prompts for resume path if not given, shows section picker.
  - `/ama` → same, plus round count and section picker.
  - `/rewrite` → the Phase 9 pipeline as an interactive flow.
  - `/score` → the Phase 10 comparison as a guided wizard.
  - `/status` → shows current KB stats, provider, model, token spend.
- These are convenience wrappers, not replacements. The explicit CLI syntax
  (`receipts ingest ...`) stays as-is for scripting and power users.
- Implementation: a `receipts interactive` or `receipts /` entrypoint that drops
  into a Textual-based command palette or a simple `prompt_toolkit` REPL.
- The slash commands should feel like a chat — forgiving on typos, suggesting the
  right command if the user types something close.

**Phase 12 — evidence-mined quantification & score-aware rewriting**
- The smoke test proved the honesty constraint works: the rewriter stripped
  unverifiable numbers and the ATS composite *dropped* (-5.5). The fix is never
  to inflate — it's to mine numbers the code CAN prove and put those in instead.

  **12A — code metrics miner (`mine/code_metrics.py`, zero LLM calls)**
  - Static counters over the ingested codebase: API route definitions (FastAPI
    `@router.*`/`@app.*` decorators), SQLAlchemy models, Alembic migrations,
    React/Vue components, service modules, test functions, languages + LOC
    split. Regex-first (works on Windows), tree-sitter where available.
  - Output: a typed `CodeFacts` report ("22 routes, 7 models, 31 components,
    4 migrations, 14 services") with file-level provenance for every count —
    each number must be traceable to the files that produced it.

  **12B — git history evidence (`mine/git_evidence.py`)**
  - Duration and collaboration claims are unprovable from code content but
    provable from history: commit timespan ("2 years"), distinct contributor
    count ("team of 5"), merge/PR volume. Use GitPython, handle shallow clones
    and non-repos gracefully (return "no history available", never guess).

  **12C — grounded rewrite enrichment**
  - Feed `CodeFacts` + git evidence + the keyword-gap "can add (code supports
    it)" list into the rewriter prompt. Rules: a rewrite may only use numbers
    present in `CodeFacts`/git evidence; JD keywords may only be woven in if
    the gap analysis marked them addable. Removing an unprovable number and
    adding a provable one in the same edit is the ideal outcome.

  **12D — score-aware rewrite loop**
  - After rewriting, score original vs rewritten (free, no LLM). If any
    dimension dropped, one constrained re-prompt: "keep quantification — use
    only these code-proven numbers: [...]". Max 2 iterations, then report
    honestly whatever the final delta is. Never trade honesty for score.

  **12E — ATS keyword extraction fix**
  - The scorer currently counts generic JD words ("software", "engineer",
    "requirements") as keywords, deflating every score. Filter to
    skills/tools/tech nouns (expand stop-list + prefer known-tech and
    capitalized/compound terms). Recalibrate tests.

**Phase 13 — robustness & provider hardening**
  **13A — batch verdict parser hardening**
  - gemini flash-lite sometimes wraps JSON in markdown fences or keys verdicts
    by claim text instead of index; those claims currently fall back to
    `plausible` with "could not be parsed". Accept: fenced JSON, string
    indices, claim-value keys, single-object responses. Keep the fallback for
    anything still unparseable — never guess a verdict.

  **13B — TeX replacement by identity, not fuzzy text**
  - 4 of 7 rewrites were skipped because the model restructured bullets too
    heavily for fuzzy matching. Thread the bullet's identity (source span from
    the parser) through claim → verification → rewrite, so `tex_rewriter`
    replaces by position and never misses. Keep fuzzy matching only as the
    legacy fallback for externally supplied rewrites.

  **13C — OpenAI-compatible endpoint support (`OPENAI_BASE_URL`)**
  - Several hosts serve strong open models (e.g. gpt-oss-20b) behind
    OpenAI-compatible APIs with free tiers (Groq, OpenRouter — verify current
    availability at implementation time, do not assume). A single
    `OPENAI_BASE_URL` config var on the existing OpenAI adapter unlocks them
    while staying pure BYOK. No default value pointing at any paid API.

**Phase 14 — defense dossier & readiness tracking (the placement-student moat)**
  **14A — dossier export (`prep/dossier.py`)**
  - `receipts dossier resume.tex ./project -o dossier.md`: one study document
    assembled from data the pipeline already produces — per bullet: verdict,
    the exact evidence files/lines, the 2–3 questions an interviewer would
    most likely ask (section-aware, reuse AMA prompts), a grounded model
    answer, and known weak spots from past AMA sessions. Markdown first;
    optional HTML. This is the night-before artifact.

  **14B — readiness tracking (`prep/readiness.py`)**
  - Persist AMA rounds (SQLite, alongside the ledger): per-section held-up
    ratios across sessions. `receipts readiness` shows the trend and
    recommends the weakest section to drill next. AMA gains `--save` (default
    on) and the summary shows deltas vs the previous session.

  **14C — interview round presets**
  - `--style service|product|startup` on AMA: service = fundamentals +
    "explain your project simply"; product = design tradeoffs + depth;
    startup = ownership + shipping speed. Implemented as prompt/weighting
    variants on the existing section-aware system prompts.

**Phase 15 — multi-repo verification**
- Resumes have 2–5 projects; today one KB per run means every other project's
  claims read "unsupported". Extend the entry picker to map each resume entry
  to its own ingested KB (`--map "one more light=./oml" --map "receipts=./receipts"`,
  interactive fallback). Verification routes each entry's claims to its KB;
  skills claims check across all mapped KBs. Entries with no mapped KB keep
  the current "no codebase provided" behavior.

**Phase 16 — model answers everywhere (close the feedback loop)**
- Today the AMA loop asks a question, takes the answer, asks a follow-up,
  judges it — and never shows what a good answer would have been. The dossier
  generates ONE model answer per bullet (first question only). Fix both:

  **16A — AMA answer reveal**
  - New `generate_model_answer(result, question, provider)` in
    `ama/interviewer.py`, mirroring `generate_question`'s shape and reusing the
    dossier's grounded-answer prompt: 3–5 sentences, grounded ONLY in the
    round's `VerificationResult.evidence` — never invents numbers, files, or
    capabilities. Shown after the assessment in BOTH the CLI round loop and the
    Textual AMA app.
  - No-evidence branch (unsupported claims, non-code sections): the reveal
    switches to honest-reframe guidance — how to answer without overclaiming —
    instead of pretending evidence exists. The honesty constraint applies to
    model answers exactly as it does to verdicts.
  - The new completion is metered into the ledger and the TUI token counter
    like every other call.

  **16B — persist the model answer**
  - Add a `model_answer` column to the `rounds` table in
    `~/.receipts/readiness.db` (additive migration — existing DBs keep working,
    old rows read as empty). `receipts readiness`'s "recent stumbles" then show
    the answer you should have given next to the one you gave.

  **16C — dossier: one model answer per question**
  - Upgrade `_DOSSIER_SYSTEM`'s contract from
    `{"questions": [...], "model_answer": "..."}` to one answer per question;
    `DossierEntry.model_answer: str` becomes `model_answers: list[str]`;
    `render_markdown` prints each answer as a blockquote directly under its
    question. Same grounding rules as 16A.

**Phase 17 — complete the slash-command palette**
- Six CLI commands still have no REPL equivalent: `check`, `setup`, `tui`,
  `export`, `ledger`, `dashboard`. Add each as a slash command using the
  existing `_register` decorator pattern in `interactive/repl.py`, with the
  `_prompt*` helpers for arguments:
  - `/check` — provider connectivity check (no content sent).
  - `/setup` — runs the first-time setup wizard.
  - `/tui` — prompts resume + codebase, launches the Textual verify app.
  - `/export` — prompts a .md or .tex path, converts to PDF.
  - `/ledger` — prompts lifetime vs. current-session view.
  - `/dashboard` — launches the one-screen status TUI.
- While in there: the REPL handlers hardcode threshold 0.5 where the CLI
  exposes `--threshold` — leave the default but stop hiding it (mention it in
  /help output).

**Phase 18 — scale provisioning: large multi-source knowledge bases**
- Resume-agnostic scenario: any user ingests several sources — project repos,
  work-experience codebases, everything they can point the tool at — and the
  KB grows from ~300 artifacts to 1000+. The RAG design already keeps per-call
  LLM context constant (only the top-k retrieved chunks ever reach the model,
  no matter how big the KB gets) and Chroma comfortably handles far more
  vectors than this. The real bottlenecks at this scale are ingest budgeting
  and retrieval calibration:

  **18A — budget scaling & smarter allocation**
  - The ingest token budget is a fixed default today, allocated greedily in
    directory-walk order — alphabetically early files eat the budget and one
    big folder can starve the rest. Make the budget configurable (`--budget`,
    default auto-scaled to corpus size) and allocate by importance: source
    files over config/boilerplate, spread across top-level directories.
    Always report exactly what was dropped — silent truncation reads as
    "covered everything" when it didn't.

  **18B — incremental re-ingest**
  - Artifacts are already content-addressed; re-ingesting a source should
    upsert only new/changed artifacts instead of re-embedding the entire
    corpus — a 10-minute re-index becomes seconds after small edits. Show
    progress and an ETA on large first-time ingests so a 1000-artifact embed
    doesn't look like a hang.

  **18C — retrieval calibration at scale**
  - With a heterogeneous 1000+ artifact corpus, near-miss evidence
    cross-contaminates: a claim about project A can retrieve plausible-looking
    chunks from work repo B, producing a false "Verified". Store a source
    label in chunk metadata, filter retrieval by the entry's mapped source
    (extends the Phase 15 router), and re-validate the similarity threshold
    against a large mixed corpus — measure it, don't hand-wave it. This is
    the honesty constraint applied to scale: a bigger KB must never make
    verification *more* credulous.

  **18D — non-code sections stay honest at scale**
  - Publications, certifications, education never gain fake code evidence
    just because the corpus got bigger — the plausible short-circuit stays
    exactly as strict. Skills claims keep searching across all mapped sources.

**Phase 19 — remote sources: GitHub-first ingestion & JD-by-URL**
- `receipts ingest <github-url>` already shallow-clones and embeds — but the
  KB it produces is keyed by the random temp-dir path, so verify/ama/dossier
  can never find it again. Make remote repos first-class:

  **19A — durable KB identity for URLs**
  - Key remote KBs by normalized URL (`owner_repo_<hash8>`) instead of the
    temp path, and keep a small manifest (`~/.receipts/kb/manifest.json`)
    mapping source (URL or local path) → KB dir. Re-ingesting the same URL
    reuses/refreshes the same KB. `verify`, `ama`, `dossier`, `rewrite`, and
    `--map` accept a URL or manifest alias anywhere they accept a folder.

  **19B — private repos & branches**
  - `GITHUB_TOKEN` env var (BYOK-style, never stored, never logged) injected
    into HTTPS clone URLs when present; `--branch` option; optional full-depth
    clone flag so Phase 12B git evidence (timespan, contributors) works on
    remote repos too — depth=1 currently erases history.

  **19C — JD from a URL**
  - `--jd-url` alongside `--jd` on verify/rewrite/score: fetch the page, strip
    HTML to text, feed the existing keyword-gap and ATS paths. Job boards that
    block bots (LinkedIn, Indeed) fail gracefully with "copy the JD text into
    a file and pass --jd" — never a crash, never silent.

**Phase 20 — universal language coverage (extraction parity)**
- The product promise is "verify claims against your codebase" — with no
  fine print about which language the codebase is written in. Today the
  extractor produces real function/class-level evidence for exactly five
  extensions (.py .js .jsx .ts .tsx); every other language falls back to a
  first-100-lines plain-text excerpt, which in most compiled/JVM languages
  is import boilerplate. Result: users of other stacks get "Unsupported"
  verdicts caused by missing evidence, not false claims — an honesty bug,
  not a feature gap.
- Bring the mainstream language set to parity: Java, Kotlin, Go, Rust,
  C/C++, C#, PHP, Ruby, Swift — chosen by usage share, not by any one
  resume. Each gets: a tree-sitter grammar where
  tree-sitter-language-pack provides one (Linux/macOS), and a regex
  signature fallback (the path that matters on Windows, where tree-sitter
  is disabled).
- Smarter fallback for anything still unsupported: skip past the
  import/package block before excerpting and raise the excerpt cap, so
  file-head boilerplate stops crowding out real logic.
- Fixture test per language family: a claim that is true of the fixture
  repo must flip from Unsupported to Verified once its language lands —
  same test shape for every language, no language privileged.

**Phase 21 — TUI everywhere**
- Today only three flows have a Textual UI: `tui` (verify), `ama --tui`, and
  `dashboard`; `ingest --tui` exists but is local-folder-only. Everything else
  (score, rewrite, dossier, readiness, ledger, export, check/setup) is plain
  terminal output. Bring every screen up to the same standard:
  - A unified app shell: one Textual application with a screen per workflow
    (ingest, verify, score, rewrite diff, dossier browser, AMA chat,
    readiness trends, ledger), switchable without exiting; each command's
    `--tui` flag deep-links straight to its screen.
  - The persistent status bar (provider, model, live token/cost) appears on
    every screen, not just verify/AMA.
  - Long operations get real progress: embedding progress + ETA during
    ingest, per-bullet progress in dossier/rewrite, streaming text where the
    provider supports it.
  - Screens that render data (score breakdown, readiness trend, ledger) get
    proper tables/bars instead of printed text; the rewrite screen keeps the
    side-by-side diff.
  - Keyboard-first: consistent bindings across screens (q quits the screen,
    ? shows help), documented in a footer bar.
  - The plain CLI output stays as-is for scripting — TUI is additive, never a
    replacement (same rule as the slash commands).

**Phase 22 — next-generation retrieval (beyond kNN)**
- Today retrieval is single-shot dense kNN: embed the claim, take the nearest
  chunks by cosine distance, done. That has two blind spots: (a) exact
  identifiers ("Alembic", "pgvector", "docker-compose") are lexical signals
  that embeddings blur, and (b) corpus-level claims ("microservices
  architecture", "22 routes", "modular service layer") are properties of the
  WHOLE repo that no single chunk can evidence. Upgrade the stack with the
  current state of the art, kept local-first and free-tier friendly:

  **22A — hybrid retrieval (dense + sparse + fusion)**
  - Add a BM25 lexical index alongside Chroma (pure-Python, e.g. rank_bm25 or
    built from scratch — no heavy deps), query both, merge with reciprocal
    rank fusion. Zero LLM calls, biggest single win for code because resume
    claims are full of exact tech names that BM25 nails and embeddings miss.

  **22B — contextual chunk enrichment at ingest**
  - Before embedding, prepend each chunk with a one-line generated context
    ("auth middleware in backend/api, validates Clerk JWTs...") — Anthropic's
    contextual-retrieval technique. One cheap LLM call per artifact at ingest
    time (free on Ollama, metered like everything else), dramatically better
    disambiguation at query time. Cache by content hash so re-ingest doesn't
    regenerate.

  **22C — corpus-level intelligence (the "knows the whole repo" layer)**
  - Hierarchical summaries, RAPTOR-style but pragmatic: per-file summaries →
    per-directory summaries → one repo-level architecture summary, each
    embedded as first-class searchable artifacts. A claim about overall
    architecture retrieves the repo summary; a claim about a feature
    retrieves the module summary; a claim about a function retrieves the
    chunk. Plus: inject Phase 12 CodeFacts (route/model/component counts) and
    a lightweight import/dependency map as global evidence available to every
    verification call. This — not a bigger k — is what gives the tool "raw
    intelligence of the entire KB".

  **22D — query-side intelligence**
  - Multi-query expansion: rewrite each claim into 2-3 search queries phrased
    the way code would look ("reduced query latency" → "index creation",
    "caching", "async batching"). HyDE for vague/numeric claims: generate a
    hypothetical code snippet that WOULD prove the claim, embed that, search
    with it. Both use the configured provider, both metered.

  **22E — reranking + bounded iterative retrieval**
  - LLM-as-reranker: fuse top-20 candidates from 22A/22C/22D, ask the model
    to rerank to top-5 before verification (works on Ollama/Gemini — no
    cross-encoder dependency). If the verifier's evidence is inconclusive,
    allow ONE reformulate-and-retry retrieval hop — bounded, never an
    unbounded agent loop.

  **22F — calibration gate (the honesty regression test)**
  - Build a small labeled benchmark: bullets with known ground truth against
    a fixture repo (true claims, subtly false claims, fabricated claims).
    Measure verdict precision/recall before and after each 22x sub-phase.
    Hard rule: a retrieval upgrade ships ONLY if the false-"Verified" rate
    does not increase — better retrieval must make the tool sharper, never
    more credulous. Every heavier feature (22B, 22D, 22E) is independently
    toggleable in config so the default path stays fast on modest machines.

---

## Future scope — beyond the CLI

These are not phases to build now. They're the strategic directions this project
can grow into once Phases 8–11 are solid.

### Research paper potential
- **Title angle**: "Codebase-Grounded Resume Verification: Measuring the Gap Between
  Claims and Evidence in Technical Hiring"
- **Core contribution**: a pipeline that uses code artifact retrieval (vector
  similarity over AST-extracted functions/classes) to classify resume bullet points
  as verified, plausible, or unsupported — with measurable precision/recall against
  a hand-labeled dataset.
- **Experimental design**: build a dataset of 50–100 resume bullets (half genuine,
  half fabricated) against 10+ real open-source codebases. Measure the verifier's
  accuracy. Compare against a baseline of raw GPT-4 / Claude without code context.
  The hypothesis: grounded verification significantly outperforms ungrounded LLM
  judgment.
- **Secondary contribution**: the ATS scoring delta — does rewriting bullets with
  code evidence improve ATS pass rates? Measure against real JDs from job boards.
- **Venue**: HCI conferences (CHI, CSCW), or education-track (L@S, EDM). The
  "interview prep as retrieval-augmented generation" framing is novel.

### B2B / institutional pitch
- **Universities & placement cells**: "Give every student a free mock interviewer
  that knows their actual project code." The pitch: students get drilled on what
  they built, not generic LeetCode. Placement cells get aggregate data on which
  claims students struggle to defend (identifies weak curriculum areas).
- **Bootcamps & ed-tech**: same pitch, premium tier with Gemini/GPT-4 for higher
  quality, bulk licensing.
- **Recruiting agencies**: flip the tool — instead of the candidate using it to
  prep, the recruiter uses it to *screen*. "Candidate claims they built X. Here's
  what the code actually shows." This is the high-value enterprise play.
- **Corporate L&D**: internal teams using it to validate project contributions
  before performance reviews or promotion packets.

### Product expansion
- **Web UI**: a Next.js frontend wrapping the Python backend via FastAPI. The TUI
  stays for power users; the web UI is for the mass market.
- **GitHub App / VS Code extension**: "Connect your repo, paste your resume, get a
  report." One-click integration.
- **Multi-repo support**: verify claims across multiple codebases (most people have
  2–5 projects on their resume).
- **Interview recording & playback**: record the AMA session, let the user replay
  and annotate their answers for self-review.
- **Team mode**: a manager or mentor reviews the student's/employee's verification
  report and adds their own commentary.
- **JD matching marketplace**: scrape job descriptions, auto-match the user's
  verified skills against open roles, rank by evidence strength.

## SETUP.md — generate this and keep it current

At the end of Phase 0, and again at the end of any phase that changes how the
project is installed, configured, or run, write (or update) a file called
`SETUP.md` at the project root. Write it for a reader who is comfortable with a
terminal but has never touched this specific project before — friendly, plain
language, no assumed context. It must cover, concretely, with copy-pasteable
commands:

- How to install Python dependencies for this project (the exact commands).
- How to install and start Ollama, and which model(s) to pull, with the exact
  `ollama pull ...` commands for whatever models this project actually ended up
  using.
- How to get a free Gemini API key from Google AI Studio, and exactly which env
  var to put it in and where.
- How to create the `.env` file from `.env.example` and what each variable means
  in one plain sentence.
- How to actually run the tool for the first time end to end (a real example
  command, not a placeholder).
- What a first successful run should look like, so I know it worked.
- A short "if something goes wrong" section covering the two or three most likely
  early failure points (Ollama not running, missing API key, missing dependency).

Do not assume I remember earlier setup steps by the time I read this file — it
should stand alone.

## LEARN.md — generate this and keep it current too

Separate from `SETUP.md` (which is about installing and running the tool), maintain
a file called `LEARN.md` at the project root that teaches me how the project
actually works internally. Assume the reader (me) is vibecoding this — I'm writing
very little code myself and won't be reading the source closely until much later,
so this file is how I actually understand and can explain my own project in the
meantime. Write it like a patient teacher explaining to someone smart but new to
this specific codebase, not like API documentation.

At the end of every phase, add a new section to `LEARN.md` covering what that phase
built. Each section should answer, in plain language with no unexplained jargon:

- What problem does this piece solve? (e.g., "why do we need a secrets scanner
  before embedding anything?")
- How does it work, in plain English? Walk through the actual logic like you're
  narrating it out loud — not a list of function names, an actual explanation of
  the flow and the reasoning behind the approach.
- What would happen if this piece didn't exist? This is the question most likely to
  come up in an interview ("why did you build it that way?") so answer it directly
  every time.
- One small, concrete example of this piece in action — real input, real output,
  not an abstract description.
- New terms introduced in this phase, defined simply the first time they appear
  anywhere in the file (e.g., embeddings, vector similarity, AST parsing, token
  budget, BYOK) — assume I might not know a term even if it seems basic, and never
  assume it was defined earlier without checking.

Structure `LEARN.md` with one heading per phase, in build order, so by the end it
reads start-to-finish as a full walkthrough of the entire project — something I
could genuinely study the night before an interview and come away able to explain
any part of it, even the parts I never personally typed.

## Working style for this session

- Work phase by phase. After each phase, stop, add that phase's section to
  `LEARN.md` before doing anything else, summarize what changed in plain language
  in the chat too, and wait for my confirmation before continuing. A phase is not
  done until its `LEARN.md` section exists — treat it as part of the deliverable,
  not an optional extra.
- Prefer small, reviewable diffs over large speculative rewrites.
- If you're uncertain about a library's current API, say so and verify it (check
  the installed version, check docs, or write a two-line test script) rather than
  producing code based on a guess. I would much rather you pause and check than
  hand me something confidently wrong.
- If there's a genuine trade-off (e.g., which local Ollama model to default to,
  how to tune the "Unsupported" similarity threshold), surface the trade-off and
  your recommendation in one short paragraph rather than silently picking one.
- Never introduce a dependency on a paid API key anywhere in the default path.
- Never let the verifier or rewriter soften an Unsupported classification into
  something that sounds better than it is — the whole value of this project is
  that it doesn't flatter its own user the way a generic resume-review chatbot would.
