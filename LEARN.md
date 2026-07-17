<h1 align="center">HOW RECEIPTS WORKS</h1>

<p align="center">
  <strong>A phase-by-phase walkthrough of every moving part.</strong><br>
  <sub>Read this the night before an interview. Explain any piece like you built it.</sub>
</p>

<br>

> This file teaches you how the project works internally &mdash; not how to
> install or run it (that's [SETUP.md](SETUP.md)). Each section covers one
> build phase: what problem it solves, how the code actually works, what
> breaks without it, and a concrete example. New terms are defined the first
> time they appear.

<br>

---

## Phase 0 &mdash; Scaffold & Provider Abstraction

<details open>
<summary><strong>The foundation: one interface, any LLM</strong></summary>

### The problem

Before you can verify a single resume claim, you need a way to talk to an
LLM and get embeddings (numerical representations of text). But different
people use different providers &mdash; Ollama locally, Gemini with a free
key, OpenAI or Anthropic with a paid key. The scaffold sets up a single
interface so the rest of the code never cares which provider is behind the
curtain.

### How it works

The core abstraction is `LLMProvider` in `receipts/llm/provider.py` &mdash;
an abstract class with two methods:

| Method | What it does |
|--------|-------------|
| `complete(system, user, json_mode)` | Send a prompt, get text back + token counts |
| `embed(texts)` | Turn strings into numerical vectors for similarity search |

Every provider (Ollama, Gemini, Anthropic, OpenAI, Fake) implements this
interface. The **factory** (`llm/factory.py`) reads `RECEIPTS_PROVIDER` from
the environment, imports the right class, and hands it back. No other file
in the project ever imports a specific provider directly.

The `CompletionResult` dataclass carries the response text plus
`input_tokens`, `output_tokens`, `provider`, `model`, and a
`tokens_estimated` flag. Ollama doesn't reliably report token counts, so its
provider estimates them using **tiktoken** (a fast tokenizer library) and
sets `tokens_estimated=True` so the ledger labels them honestly.

Configuration lives in `config.py` &mdash; all settings come from
environment variables (optionally loaded from a `.env` file). No key is ever
hardcoded. Default provider: Ollama (local, free).

### What breaks without this?

Every file that needs an LLM would have to know which provider you're using
and how to call it. Changing providers would mean editing dozens of files.
Tests would need a running Ollama or a real API key. The factory + interface
pattern means swapping providers is a single env var change.

### Example

```python
from receipts.llm.factory import get_provider

provider = get_provider()          # reads RECEIPTS_PROVIDER env var
result = provider.complete(
    system="You are a helpful assistant.",
    user="What is 2+2?",
)
print(result.text)            # "4"
print(result.input_tokens)   # 18
print(result.output_tokens)  # 1
```

### New terms

| Term | Definition |
|------|-----------|
| **BYOK** | Bring Your Own Key &mdash; the user supplies their own API key for whatever provider they want. The project never ships with a key baked in. |
| **Embedding** | A fixed-length list of numbers (a vector) that represents a piece of text. Similar texts produce similar vectors, which is how we search for relevant code later. |
| **Token** | The unit LLMs use to measure text length. Roughly 3/4 of a word. LLM APIs charge per token. |
| **tiktoken** | OpenAI's fast tokenizer library. We use it to *estimate* token counts for Ollama, which doesn't report them. |

</details>

---

## Phase 1 &mdash; Ingest Pipeline

<details open>
<summary><strong>Reading a codebase without reading the wrong things</strong></summary>

### The problem

Before we can check resume claims against code, we need to actually read a
codebase. A raw `os.walk` won't do &mdash; we need to skip `.git/`
directories, respect `.gitignore`, handle git URLs, detect committed secrets,
and extract the meaningful parts of the code (functions, classes) rather
than dumping entire files.

### How it works

Four modules, run in order:

**1. `scanner.py`** &mdash; walks the project tree, respecting `.gitignore`
rules (using the `pathspec` library). Classifies files as text or binary,
detects committed virtualenvs (by looking for `pyvenv.cfg`), and builds an
ASCII tree view. Output: a `ScanResult` with file lists, skipped
directories, and warnings.

**2. `git_source.py`** &mdash; if the user passes a git URL instead of a
local path, this clones it to a temp directory using GitPython, runs the
ingest, and cleans up after. Uses a context manager so the temp dir is
always deleted, even on crashes.

**3. `secrets_scanner.py`** &mdash; runs *before anything else touches the
content*. Two detection strategies:

| Strategy | What it catches | Severity |
|----------|----------------|----------|
| **Named patterns** | Known credential formats (AWS `AKIA...`, Google `AIza...`, GitHub `ghp_...`) | HIGH |
| **Shannon entropy** | Suspiciously random strings (API keys have high entropy; normal code doesn't) | WARNING |

It also flags committed `.env` files and virtualenv directories.
`redact()` replaces confirmed secrets with `[REDACTED]` before content goes
anywhere near an LLM.

**4. `artifact_extractor.py`** &mdash; uses **tree-sitter** to pull out
individual functions, classes, and methods from Python and JavaScript files.
Each piece is an `Artifact` with file path, type, name, and code content.
A configurable **token budget** caps total extraction &mdash; once the budget
is hit, remaining artifacts are dropped (and the count is reported, never
silently).

### What breaks without this?

Without the scanner: you'd index `.git/` internals and `node_modules`.
Without the secrets scanner: you'd send API keys to your LLM provider.
Without tree-sitter: you'd embed entire files full of boilerplate, and
similarity search would return noise.

### Example

```
$ receipts ingest ./my-project

my-project/
  src/
    main.py
    utils.py
  tests/
    test_main.py
  .env          <- flagged!

SECRETS REPORT:
  [HIGH] .env - real .env file committed (likely contains secrets)

Extracted 42 artifact(s), ~8500 tokens (budget 100000).
  1 likely secret(s) redacted from artifact content.
```

### New terms

| Term | Definition |
|------|-----------|
| **tree-sitter** | A parser generator that produces real syntax trees for source code. Unlike regex, it actually understands code structure (functions, classes, arguments). |
| **Artifact** | One meaningful piece of code &mdash; a function, a class, a file excerpt. Each gets its own embedding in the knowledge base. |
| **Token budget** | A cap on how much code we extract per ingest. Prevents blowing up embedding costs on massive repos. |
| **Shannon entropy** | A measure of randomness: `H = -Sum(p * log2(p))`. English text ~4 bits/char; random API keys ~5-6 bits/char. |

</details>

---

## Phase 2 &mdash; Knowledge Base

<details open>
<summary><strong>Searching code by meaning, not by exact text</strong></summary>

### The problem

Once we've extracted code artifacts, we need to search them by meaning.
When a resume says "Built microservices with FastAPI," we need to find
FastAPI-related code even if the word "microservices" never appears in the
source.

### How it works

`verify/kb.py` wraps **ChromaDB**, an embedded vector database. Each
artifact becomes a document in a Chroma collection, stored with its code
content and metadata (file path, artifact name, type).

When you add artifacts, the KB calls `provider.embed()` to turn each code
chunk into a vector, then stores the vector alongside the text. When you
search, the KB embeds your query the same way and finds the artifacts whose
vectors are closest &mdash; this is **cosine similarity search**.

ChromaDB uses **cosine distance**:

| Distance | Meaning |
|----------|---------|
| `0.0` | Identical |
| `0.3` | Very similar |
| `0.5` | Default threshold for "relevant evidence" |
| `1.5` | Mostly unrelated |
| `2.0` | Opposite |

The KB stores files under `~/.receipts/kb/<project>/` &mdash; it never
pollutes the scanned repo with index files. Each project gets a
deterministic directory name derived from the project path.

### What breaks without this?

You'd have to do exact keyword matching. "FastAPI" in the resume would only
match files literally containing "FastAPI." You'd miss
`from fastapi import FastAPI` or a file that uses FastAPI but calls the
variable `app`. Vector similarity finds semantically related code.

### Example

```python
from receipts.verify.kb import KnowledgeBase

kb = KnowledgeBase(Path("~/.receipts/kb/myproject"))
results = kb.search("FastAPI REST endpoints", provider, n_results=5)
# Returns the 5 artifacts whose embeddings are closest to the query,
# each with a distance score (lower = more relevant).
```

### New terms

| Term | Definition |
|------|-----------|
| **Vector database** | A database optimized for storing and searching vectors. Instead of SQL queries, you search by "find the vectors most similar to this one." |
| **Cosine distance** | How far apart two vectors point. 0 = same direction (identical meaning), 2 = opposite. ChromaDB uses this by default. |
| **ChromaDB** | The specific embedded vector database we use. Runs in-process, stores on disk, no separate server. |

</details>

---

## Phase 3 &mdash; Resume Parsing & Claim Extraction

<details open>
<summary><strong>Turning LaTeX prose into verifiable claims</strong></summary>

### The problem

We need to read a `.tex` resume and understand its structure &mdash; which
section each bullet belongs to, what company/project it's under, and what
specific, verifiable claims each bullet makes (numbers, percentages,
technology names).

### How it works

**`tex_parser.py`** &mdash; parses LaTeX source into a structured
`ParsedResume` with sections, entries, and bullets. Handles rendercv-style
macros (`\section`, `\twocolentry`, `\onecolentry`, `\begin{highlights}`)
and strips formatting (`\textbf`, `\textit`, `\href`, etc.) to plain text.
Works on raw `.tex` source with regex &mdash; fast, no TeX installation
needed.

**`claim_extractor.py`** &mdash; scans each bullet for two types of claims:

| Claim type | What it catches | Example |
|-----------|----------------|---------|
| **Numeric** | Percentages, counts, latency, multipliers | "reduced by 40%", "12 microservices", "sub-200ms", "3x faster" |
| **Technology** | Tool and framework names from a curated ~100+ list | "FastAPI", "Docker", "PostgreSQL" |

Every claim carries its source bullet text, section name, and entry heading
so the verifier knows exactly where it came from.

### What breaks without this?

The verifier would have to search the KB for entire bullet texts, which are
verbose and full of filler. Extracting specific claims like "40%" or
"FastAPI" gives the vector search a focused, meaningful query instead of a
wall of resume prose.

### Example

```
Input:  "Reduced API latency by 40% using Redis caching and
         optimized PostgreSQL queries, serving 50K daily active users."

Output:
  [percentage]  40%         "Reduced API latency by 40%..."
  [count]       50K         "serving 50K daily active users"
  [technology]  Redis       "...using Redis caching..."
  [technology]  PostgreSQL  "...optimized PostgreSQL queries..."
```

### New terms

| Term | Definition |
|------|-----------|
| **rendercv** | A LaTeX resume template system. Its macros (`\twocolentry`, `\onecolentry`, `\begin{highlights}`) are what the parser targets. |
| **Claim** | A single verifiable assertion in a bullet: a number, a percentage, or a technology name. This is what gets checked against the codebase. |

</details>

---

## Phase 4 &mdash; Verification & Rewrite

<details open>
<summary><strong>The centerpiece: grounding every claim in actual code</strong></summary>

### The problem

Given extracted claims and a code knowledge base, classify each claim as
**Verified** (code clearly supports it), **Plausible** (some supporting code
but not conclusive), or **Unsupported** (no relevant code found). Then
optionally rewrite weak bullets to be honest.

### How it works

**`verifier.py`** &mdash; for each claim:

1. Search the KB with the claim value + snippet as query
2. Filter results by **distance threshold** (default 0.5)
3. If every result is farther than 0.5:

> **No evidence &rarr; Unsupported. No LLM call.**
>
> This is the single most important design decision in the project. We
> never ask the LLM to judge a claim it has no evidence for, because LLMs
> are eager to rationalize and would happily say "plausible" with zero basis.

4. If evidence exists &rarr; send claim + evidence to the LLM with a strict
   prompt: "classify ONLY based on the provided code evidence, never infer."
5. LLM returns a JSON verdict with explanation
6. Invalid JSON defaults to "plausible" (benefit of the doubt). Invalid
   verdict strings default to "unsupported" (err toward honesty).

**`rewriter.py`** &mdash; for bullets with non-verified claims:

- All claims verified? Return original unchanged, no LLM call.
- Otherwise: send bullet + verdicts to LLM with "remove unsupported, soften
  plausible, keep verified, never invent new numbers."
- Groups by bullet text to avoid duplicate calls.

**`keyword_gap.py`** &mdash; optional job-description analysis:

| Category | Meaning |
|----------|---------|
| **Addable** | Code supports it, resume doesn't mention it |
| **Ungrounded** | Resume claims it, code doesn't have it |
| **Gap** | JD wants it, you don't have it anywhere |

### What breaks without this?

The project becomes another LLM resume reviewer &mdash; "looks great!" The
entire value of Receipts is grounding judgment in code evidence. Without the
"no evidence &rarr; Unsupported, no LLM call" rule, the tool would fabricate
support for claims that have none.

### Example

```
Claim: [percentage] 40%
  Bullet: "Reduced API latency by 40% using Redis caching"
  KB search -> nearest artifact: redis_cache.py at distance 0.35
  -> Evidence found! Send to LLM.
  -> LLM: "plausible - Redis caching code exists but no latency
     measurement or 40% metric visible in codebase."

Claim: [technology] Kubernetes
  Bullet: "Deployed on Kubernetes with auto-scaling"
  KB search -> nearest artifact at distance 0.82
  -> 0.82 > 0.5 threshold -> NO relevant evidence
  -> Unsupported (no LLM call): "No Kubernetes config found."
```

### New terms

| Term | Definition |
|------|-----------|
| **Distance threshold** | Cutoff for "relevant evidence." Default 0.5 (cosine distance). Lower = stricter. Higher = more lenient. |
| **Unsupported** | Not a judgment on whether the claim is *true* &mdash; it means "this codebase can't back it up." |

</details>

---

## Phase 5 &mdash; Textual TUI

<details open>
<summary><strong>A full-screen terminal dashboard</strong></summary>

### The problem

The plain CLI dumps results as text and scrolls off the screen. For a
richer experience &mdash; file tree, claims table, and rewrites all visible
at once &mdash; we need a terminal user interface.

### How it works

`tui/app.py` is a **Textual** application. The layout:

```
+------------------+----------------------------------------+
|                  |  [Claims]  [Rewrites]  [Log]           |
|   File Tree      |                                        |
|   (left pane)    |  Sortable DataTable / RichLog          |
|                  |  (color-coded verdicts)                |
+------------------+----------------------------------------+
|  Status: ollama | 1,240 in / 380 out tokens              |
+-----------------------------------------------------------+
```

- **Claims tab** &mdash; sortable `DataTable` with Type, Value, Verdict,
  Section, Explanation. Green = verified, yellow = plausible, red =
  unsupported.
- **Rewrites tab** &mdash; `RichLog` showing original (red) vs rewritten
  (green) side by side.
- **Log tab** &mdash; `RichLog` streaming all LLM activity live.
- **Status bar** &mdash; total input/output tokens + active provider.

Verification runs in a **background worker** (`thread=True`) so the UI
stays responsive. `call_from_thread()` safely pushes results into the
table from the background thread.

### What breaks without this?

You'd run `receipts verify`, watch text scroll by, and lose track. The TUI
lets you browse claims, compare rewrites, and monitor token usage in one
screen.

### Example

```bash
$ receipts tui resume.tex ./my-project
```

Keyboard: `c` Claims, `r` Rewrites, `l` Log, `q` Quit.

### New terms

| Term | Definition |
|------|-----------|
| **Textual** | A Python framework for terminal UIs. Provides widgets (tables, trees, tabs), CSS-like styling, reactive properties, and background workers. No browser needed. |
| **Worker** | Textual's way of running long tasks without freezing the UI. `thread=True` = real OS thread. |
| **`call_from_thread()`** | Textual's safe method for updating UI widgets from a background thread. Required because UI updates must happen on the main thread. |

</details>

---

## Phase 6 &mdash; AMA / Mock Interview

<details open>
<summary><strong>Practicing under fire before the real thing</strong></summary>

### The problem

Knowing your weak bullets isn't enough &mdash; you need to practice
defending them out loud. AMA mode simulates a technical interviewer who
focuses on your weakest claims.

### How it works

`ama/interviewer.py` runs an interactive loop:

**Selection** &mdash; weighted random via `random.choices`:

| Verdict | Weight | Meaning |
|---------|--------|---------|
| Unsupported | 3 | Asked about 3x more often |
| Plausible | 2 | Asked about 2x more often |
| Verified | 1 | Baseline frequency |

Each selected bullet goes through five steps:

1. **Question** &mdash; LLM generates a pointed technical question targeting
   the specific claim
2. **Your answer** &mdash; you type your response
3. **Follow-up** &mdash; LLM reads your answer and asks a natural follow-up
4. **Your follow-up** &mdash; you respond again
5. **Assessment** &mdash; LLM judges: `held_up: true/false` + one-sentence
   verdict

**Summary** &mdash; after all rounds: strengths, weaknesses, overall
assessment.

All LLM calls use `json_mode=True`. Bad JSON is handled gracefully:
questions fall back to raw text, assessments default to `held_up=False`.

### What breaks without this?

You'd know which bullets are weak but wouldn't practice articulating why.
"I can't remember the details" on a bullet *you wrote* is worse than not
having the bullet at all. AMA forces you to confront your weakest claims
before a real interviewer does.

### Example

```
--- Round 1/3 ---
  [unsupported] Reduced API latency by 40% using Redis caching

Q: What metrics did you measure before and after adding Redis,
   and how did you arrive at the 40% figure?
Your answer: P95 latency in Datadog. Before: ~500ms. After: ~300ms
   on the product listing endpoint.

Follow-up: What was your cache invalidation strategy?
Your answer: TTL-based, 5 min. One incident with stale prices led us
   to add event-driven invalidation for price changes.

  Held up: Clear understanding of caching and real-world trade-offs.
```

### New terms

| Term | Definition |
|------|-----------|
| **Weighted random selection** | Picking items randomly with some more likely than others. `random.choices(population, weights=...)` in Python. |

</details>

---

## Phase 7 &mdash; Packaging, Release & Ledger

<details open>
<summary><strong>Ship it, track it, BYOK it</strong></summary>

### The problem

Three things: (1) making the tool installable via `pip install`, (2)
tracking every LLM call's token usage and cost, (3) completing the provider
set so end users can plug in any key.

### How it works

**Packaging:**

| Piece | What it does |
|-------|-------------|
| `pyproject.toml` | Full PyPI metadata, entry point `receipts = "receipts.cli:main"` |
| `uv build` | Produces wheel + source distribution |
| `publish.yml` | GitHub Actions on `v*` tags: test &rarr; trusted publishing to PyPI |
| `ci.yml` | Lint + tests on every push/PR (Ubuntu + Windows, Python 3.10 + 3.12) |

**Token Ledger:**

| Module | What it does |
|--------|-------------|
| `pricing_table.py` | $/1K-token lookup per provider/model. Ollama = $0, unknown = $0. |
| `token_ledger.py` | SQLite-backed log (`~/.receipts/ledger.db`). Records provider, model, tokens, cost, session ID. |
| `receipts ledger` | CLI command showing lifetime totals. |

**BYOK Provider Adapters:**

| Provider | Install | Note |
|----------|---------|------|
| Anthropic | `pip install codebase-receipts-cli[anthropic]` | No embeddings API &mdash; `embed()` raises with actionable message |
| OpenAI | `pip install codebase-receipts-cli[openai]` | Supports chat + embeddings |

Both are optional dependencies so Ollama/Gemini users don't pull extra SDKs.

### What breaks without this?

Without packaging: every user clones the repo and runs `uv sync`. Without
the ledger: no idea what you're spending, especially switching between free
and paid providers. Without the adapters: the "bring your own key" pitch is
hollow.

### Example

```bash
$ pip install codebase-receipts-cli

# After some runs...
$ receipts ledger

Lifetime token ledger
  Sessions:      3
  LLM calls:     47
  Input tokens:  125,400
  Output tokens: 18,200
  Est. cost:     $0.0000    # Ollama = free
```

### New terms

| Term | Definition |
|------|-----------|
| **Trusted publishing** | PyPI's mechanism for publishing from CI without API tokens. Uses OIDC (OpenID Connect) to prove the GitHub Actions workflow's identity. |
| **Optional dependency** | Not installed by default. `pip install pkg[extra]` installs the base + the extra. Declared in `pyproject.toml` under `[project.optional-dependencies]`. |

</details>

---

## Phase 10 &mdash; ATS Scoring & Comparison Engine

<details open>
<summary><strong>What problem does this solve?</strong></summary>

You've rewritten your resume bullets with Phase 9 &mdash; but did they actually
get *better* in a measurable way? "Better" in the ATS world means: more JD
keywords matched, stronger action verbs, more quantified achievements, complete
sections, and concise formatting. Without a scoring engine, you're flying blind
&mdash; you can't tell if your rewrites moved the needle or accidentally made
things worse.

Phase 10 gives you an objective scorecard: five independent dimensions, each
0&ndash;100, weighted into a composite. Score your original, score your rewrite,
see the delta per dimension. Then a statistical layer tells you whether the
improvement is real or just noise.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### The Scorer (`ats/scorer.py`)

The scorer takes a parsed resume and a job description (plain text) and produces
an `ATSScore` &mdash; five dimension scores plus a weighted composite.

**Step 1 &mdash; Tokenization & keyword extraction.** Both the JD and resume are
tokenized into meaningful terms (stripping stop words). The JD tokens get ranked
by TF-IDF weight &mdash; frequent terms that are specific to *this* JD (not
generic English) bubble to the top. We take the top 30 JD keywords and check how
many appear in the resume text.

**Step 2 &mdash; Bullet analysis.** Every `\item` bullet gets individually
analyzed:
- Does it start with a strong action verb? (from a curated list of ~70: "architected",
  "deployed", "optimized", etc.)
- Does it contain a measurable number? (percentages, dollar amounts, counts)
- How many words is it? (too long or too short both penalize)

**Step 3 &mdash; Section completeness.** The scorer checks whether the resume has
all four "expected" sections (Education, Experience, Projects, Skills) plus any
bonus sections (Certifications, Publications). Missing a core section costs points.

**Step 4 &mdash; Brevity & formatting.** Average bullet length, proportion of
too-long bullets (>35 words), too-short bullets (<6 words), total bullet count.
A well-formatted resume scores high; a wall-of-text resume gets penalized.

**Step 5 &mdash; Weighted composite.** Each dimension has a weight:
- Keyword match: 2.0 (most important &mdash; ATS systems primarily scan for keywords)
- Quantification: 1.5 (numbers catch recruiter eyes)
- Action verbs: 1.0
- Section completeness: 0.75
- Brevity: 0.75

The composite is the weighted average of all five scores.

### The Comparator (`ats/comparator.py`)

Scores two resumes (original and rewritten) against the same JD, then produces a
`ComparisonReport` with per-dimension deltas and a net composite change. If the
rewrite scored *worse* on any dimension, that shows up clearly.

### The Stats Module (`ats/stats.py`)

Uses **bootstrap resampling** (no scipy needed) to compute confidence intervals
on per-bullet metric improvements. It pairs bullets from before/after, computes
the delta for action verbs and quantification, then resamples 1000 times to
estimate where the "true" mean improvement likely falls.

The significance test is conservative: improvement is "significant" only if the
composite improved AND at least one per-bullet CI's lower bound is above zero (or
the composite delta is &ge;5 points).

</details>

<details open>
<summary><strong>What breaks without this?</strong></summary>

Without the scorer, you have no objective way to measure whether your resume
edits actually improved your ATS pass rate. You're guessing. With it, you get a
concrete number: "Your keyword match went from 43 to 71 (+28), your composite
went from 52 to 74 (+22)." That's the kind of result you can put in a research
paper or show to a user as proof the tool works.

Without the statistical layer, a single point improvement could be noise. The
bootstrap CI tells you: "with 95% confidence, the true improvement in action verb
usage is between +0.3 and +0.8 per bullet." That's rigorous enough for a paper.

</details>

<details open>
<summary><strong>Concrete example</strong></summary>

```
$ receipts score resume.tex jd.txt --compare resume_optimized.tex --stats

Scoring resume.tex against jd.txt ...

ATS Score: 74.2/100

  keyword_match           71/100  ██████████████░░░░░░
    21/30 top JD keywords found. Missing: kubernetes, terraform, grafana
  action_verbs            83/100  ████████████████░░░░
    5/6 bullets start with a strong action verb.
  quantification          66/100  █████████████░░░░░░░
    4/6 bullets contain measurable numbers.
  section_completeness    85/100  █████████████████░░░
    4/4 core sections present.
  brevity                 90/100  ██████████████████░░
    Avg 14 words/bullet across 6 bullets.

Before/After Comparison:
Composite: 52.3 → 74.2 (+21.9)

  keyword_match            43 →  71  (+28)
  action_verbs             33 →  83  (+50)
  quantification           22 →  66  (+44)
  section_completeness     85 →  85  (+0)
  brevity                  80 →  90  (+10)

  Resume improved by +21.9 points.

Statistical Analysis:
Composite improvement: +21.9 points
Bullets: 6 → 6
Statistically significant: Yes

  Keyword match        +28.0 [+28.0, +28.0] (95% CI, n=1)
  Action verbs         +0.83 [+0.50, +1.00] (95% CI, n=6)
  Quantification       +0.67 [+0.33, +1.00] (95% CI, n=6)
```

</details>

<details open>
<summary><strong>Key design decisions</strong></summary>

1. **Zero external dependencies.** No spaCy, no sklearn, no numpy. TF-IDF and
   bootstrap are implemented from scratch with stdlib `math`, `random`, and
   `collections.Counter`. This keeps the install tiny and the IP defensible.

2. **Text-based scoring only.** We never parse a PDF image or use multimodal AI.
   The `.tex` source goes through our existing `parse_resume()` pipeline, giving
   us structured bullets to analyze. This means zero cost per scoring run.

3. **Weighted dimensions, not a black box.** Each dimension's score and reasoning
   are fully transparent. The user sees *why* they scored 43 on keywords (and
   which keywords are missing). This is the opposite of opaque ATS systems that
   just say "67% match."

4. **Deterministic bootstrap.** The stats module uses `seed=42` by default, so
   the same input always produces the same CI. This makes tests reliable and
   results reproducible.

5. **Conservative significance.** We don't claim improvement is "significant"
   unless both the composite improved AND per-bullet CIs support it. This
   prevents the tool from overpromising &mdash; consistent with the project's
   "never fabricate" philosophy.

</details>

### New terms

| Term | Definition |
|------|-----------|
| **TF-IDF** | Term Frequency &times; Inverse Document Frequency. A way to find important words in a document by balancing how often they appear against how common they are across all documents. A word that appears a lot in the JD but not in generic English is highly weighted. |
| **Bootstrap resampling** | A statistics technique where you simulate "what would happen if we ran this experiment many times" by randomly re-drawing samples from your data with replacement. After 1000 resamples, you can estimate confidence intervals without assuming any particular distribution. |
| **Confidence interval (CI)** | A range that likely contains the true value. A "95% CI of [+0.3, +0.8]" means: if we repeated this measurement many times, 95% of the intervals would contain the real answer. |
| **BM25** | Best Match 25 &mdash; a ranking function used by search engines (like Elasticsearch). TF-IDF's more sophisticated cousin. We use a TF-IDF approximation since our scale is small. |
| **Composite score** | A single number summarizing multiple dimensions, computed as a weighted average. Each dimension contributes proportionally to its assigned weight. |

</details>

---

## Phase 11 &mdash; Slash-Command UX & Interactive Wizard

<details open>
<summary><strong>What problem does this solve?</strong></summary>

Up to now, every Receipts feature requires memorizing CLI flags:
`receipts verify resume.tex ./my-project --rewrite --jd jd.txt`. That's fine for
power users and scripts, but terrible for someone running it the first time.

Phase 11 adds an interactive REPL (Read-Eval-Print Loop) where you type
`/ingest`, `/verify`, `/ama`, `/rewrite`, `/score`, or `/status` and the tool
walks you through it step by step &mdash; prompting for file paths, section
filters, yes/no options &mdash; so you never need to look up the `--help` output.

The slash commands are convenience wrappers, not replacements. The explicit CLI
syntax stays for scripting. The interactive mode is for humans exploring the tool
for the first time.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### Entry point

Run `receipts interactive` to drop into the REPL. You see an ASCII banner and a
`receipts>` prompt. Type any slash command (with or without the `/`), and it
guides you through the flow.

### Command registry

Each command is a decorated function registered in a global `_COMMANDS` dict.
Each has a primary name, aliases, help text, and a handler function. For example,
`/ama` also responds to `/a`, `/interview`, and `/mock`.

```
/help       (h, ?)        — Show available commands
/status     (s, info)     — Provider, KB stats, token spend
/ingest     (i, index)    — Ingest a codebase
/verify     (v)           — Verify resume claims
/ama        (a, interview, mock) — Mock interview
/rewrite    (r, rw, optimize)    — ATS-optimized rewrite
/score      (sc, ats)     — ATS scoring engine
/quit       (q, exit, bye) — Exit
```

### Fuzzy matching

If you mistype a command, the REPL uses `difflib.get_close_matches` to find the
closest match. Type "verfy" and it runs `/verify`. Type "inges" and it runs
`/ingest`. If nothing is close enough (cutoff 0.5), it suggests the top 3
possibilities instead of silently failing.

### Interactive prompts

Each command handler prompts for the required inputs interactively:
- File paths (with existence validation)
- Section filters (comma-separated, optional)
- Yes/no options (rewrites, TUI mode, PDF compilation)
- Numeric inputs (round count, token budget)

Before any LLM-dependent operation, the REPL checks if the configured provider is
actually reachable. If not, it shows a clear error message pointing the user to
their `.env` config.

### Delegating to existing code

The handlers don't duplicate logic &mdash; they call the same internal functions
(`_run_verify`, `_run_score`, etc.) that the Typer CLI uses. The REPL is purely
a UX layer on top of the existing pipeline.

</details>

<details open>
<summary><strong>What breaks without this?</strong></summary>

Nothing in terms of functionality &mdash; every feature still works via the
explicit CLI. But without it, a new user has to read `--help` output for six
different subcommands, remember which flags go where, and get the argument order
right every time. The interactive mode eliminates that entire friction surface.

For a product pitch, this is also the difference between "power tool" and
"approachable product." A university placement cell can tell students to run
`receipts interactive` and type `/ingest` &mdash; no CLI literacy required.

</details>

<details open>
<summary><strong>Concrete example</strong></summary>

```
$ receipts interactive

  ┌─────────────────────────────────────────────┐
  │  RECEIPTS — Interactive Mode                │
  │                                             │
  │  Type /help for commands, /quit to exit.    │
  │  Just start typing — I'll figure it out.    │
  └─────────────────────────────────────────────┘

  receipts> /score

  ATS Score

  Resume .tex path: resume.tex
  Job description file path: jd.txt
  Compare against another .tex? (path or Enter to skip): resume_optimized.tex
  Show statistical analysis? (y/n) [y]: y

  Scoring resume.tex against jd.txt ...
  ATS Score: 74.2/100
  ...

  receipts> verfy

  Verify resume claims
  Resume .tex path: ...

  receipts> xyzabc
  Unknown command: 'xyzabc'. Type /help for options.

  receipts> /quit

  Later. Go crush that interview.
```

Note how "verfy" (typo) was fuzzy-matched to `/verify` automatically.

</details>

<details open>
<summary><strong>Key design decisions</strong></summary>

1. **stdlib `input()` instead of prompt_toolkit.** prompt_toolkit would add
   autocompletion and syntax highlighting, but it's another dependency. The stdlib
   approach works everywhere, even in basic terminals and CI environments. If we add
   prompt_toolkit later, the command registry and handlers don't change at all.

2. **Handlers delegate, never duplicate.** Every slash command calls the same
   internal function as the Typer CLI. If the verify pipeline changes in the
   future, both the CLI and the REPL get the update automatically.

3. **Provider check before LLM operations.** Before running any command that needs
   the LLM (ingest, verify, ama, rewrite), the REPL probes the provider. This
   catches "Ollama isn't running" or "missing API key" errors *before* the user
   types all their inputs, not after.

4. **Forgiving input.** Slash is optional (`verify` and `/verify` both work).
   Case doesn't matter (`HELP`, `Help`, `help` all work). Aliases cover common
   abbreviations and synonyms. Fuzzy matching catches typos. The goal: never say
   "unknown command" when the user's intent is obvious.

5. **Graceful failure.** Every handler wraps its operation in try/except. A
   provider error, missing file, or empty KB shows a colored message and returns
   to the prompt &mdash; never crashes the REPL.

</details>

### New terms

| Term | Definition |
|------|-----------|
| **REPL** | Read-Eval-Print Loop. A program that reads user input, evaluates it, prints the result, and loops back to read again. Python's interactive shell (`>>>`) is a REPL. Our REPL reads slash commands instead of Python code. |
| **Fuzzy matching** | Finding approximate string matches instead of requiring exact equality. `difflib.get_close_matches("verfy", ["verify", "ingest"])` returns `["verify"]` because it's "close enough" (using a similarity ratio). |
| **Command registry** | A dict that maps command names (and aliases) to handler functions. When the user types a command, we look it up in the registry and call the associated function. This pattern makes adding new commands trivial. |

</details>

---

## Phase 12 &mdash; Evidence-Mined Quantification & Score-Aware Rewriting

<details open>
<summary><strong>What problem does this solve?</strong></summary>

Phase 10's smoke test exposed an uncomfortable truth: honest rewriting made
the ATS score go DOWN (-5.5 points). The rewriter stripped unverifiable
numbers like "15+ modules" and "sub-2s latency" &mdash; correct behavior,
but the quantification score fell 22 points because vague qualitative
phrases replaced concrete numbers.

The fix is NOT to inflate. It's to notice that the codebase itself is full
of numbers that ARE provable: how many API routes exist, how many database
models, how many UI components, how long the project was actively developed,
how many people contributed. Phase 12 mines those facts and teaches the
rewriter to substitute provable numbers for unprovable ones. An honest
resume can now also be a quantified resume.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### The Code Metrics Miner (`mine/code_metrics.py`)

Pure static analysis &mdash; zero LLM calls, zero cost. It reuses the Phase 1
scanner (so `.gitignore` is respected) and runs regex counters over every
text file:

- **API routes**: FastAPI/Flask decorators (`@router.get(...)`) and
  Express-style registrations (`app.post('/...')`).
- **Database models**: classes inheriting `Base`, `db.Model`, or
  `models.Model`.
- **Migrations**: files under `alembic/versions/` or `migrations/`.
- **UI components**: capitalized `function`/`const` definitions in
  `.tsx`/`.jsx` files.
- **Tests**: `def test_*` in Python, `it(`/`test(` in JS/TS.
- **Service modules**: `*_service.py` files or anything in a `services/`
  folder.
- **Languages**: non-blank lines of code per file extension.

Every count keeps a list of the files that produced it &mdash; provenance.
If a rewritten bullet says "40 API routes", you can point at the exact
files. Real output from the One More Light codebase: 40 API routes, 8
database models, 116 UI components, 13 service modules, TypeScript 7,794
LOC + Python 5,026 LOC.

### The Git Evidence Miner (`mine/git_evidence.py`)

Some claims are invisible to code content but provable from history:
"2 years of development" (first-to-last commit dates), "team of 5"
(distinct commit authors), "shipped 40 features" (merge count). GitPython
reads the local repo; if the folder isn't a repo or has no commits, the
result honestly says "unavailable" instead of guessing.

### Grounded Rewriting (`verify/rewriter.py` extended)

The rewrite prompt now carries two optional blocks:

1. **PROVABLE FACTS** &mdash; the mined numbers, with the rule: "when you
   remove an unprovable number, replace it with a relevant number from this
   list. You may ONLY use numbers that appear here or in verified claims."
2. **CODE-SUPPORTED KEYWORDS** &mdash; the keyword-gap analysis (Phase 4)
   already computes which JD keywords the codebase can justify. Those now
   flow into the prompt: "weave one in ONLY where it fits."

So instead of "15+ interconnected product modules" becoming "a complex
suite of modules" (vague, score drops), it can become "40 API routes across
13 service modules" (specific, provable, score rises).

### The Score-Aware Loop (`rewrite/optimizer.py`)

After rewriting, each bullet is checked with the same detectors the ATS
scorer uses: did the rewrite LOSE all concrete numbers the original had?
Did it stop starting with a strong action verb? If yes, ONE constrained
retry: the prompt names the regression and repeats the provable-numbers
rule. The retry is only accepted if it actually fixes the regression &mdash;
otherwise the first honest rewrite stands. Honesty always outranks score;
the loop just refuses to accept *lazy* honesty.

### The Keyword Extraction Fix (`ats/scorer.py`)

The scorer was counting "software", "engineer", "requirements" as JD
keywords &mdash; words in literally every job posting &mdash; deflating
every score. Now: a generic-JD-word filter removes them, known tech terms
get a 2.5x ranking boost, and trailing punctuation is stripped from tokens
("skills." vs "skills"). Same resume, same JD: keyword match went 30 &rarr;
53 and composite 71.6 &rarr; 79.3 purely from measuring correctly.

</details>

<details open>
<summary><strong>What breaks without this?</strong></summary>

Without evidence mining, honesty and ATS performance are enemies: every
unprovable number the rewriter removes lowers the score, so users face a
choice between an honest resume and a competitive one. That tension would
kill the product &mdash; nobody ships a tool that makes resumes measurably
worse. Mining flips the trade-off: the codebase supplies *better* numbers
than the inflated ones, because they're specific and defensible in an
interview ("40 API routes &mdash; want me to walk you through the router
structure?").

</details>

<details open>
<summary><strong>Concrete example</strong></summary>

```
Mining provable facts from the codebase ...
  API route definitions: 40
  Database models: 8
  UI components: 116
  Service modules: 13
  Git history: 22 commit(s) over 2026-04-17 to 2026-05-10 (~1 month(s))
  Contributors: 2

ORIGINAL:  Architected a full-stack AI wellness platform ... across
           15+ interconnected product modules.
REWRITTEN: Architected a full-stack AI wellness platform ... spanning
           40 API routes and 116 UI components across 13 service modules.
  why: Replaced the unverifiable "15+ modules" with route/component/service
       counts mined directly from the codebase.

Score-aware pass: 2 rewrite(s) had ATS regressions, 2 fixed on retry.
```

Note the git line: this repo's history spans ~1 month &mdash; so a resume
claim of "2 years" on this project would now be visibly contradicted by
the tool's own mined evidence. The tool got MORE honest and the score went
UP. That's the whole thesis.

</details>

### New terms

| Term | Definition |
|------|-----------|
| **Static analysis** | Examining code as text without running it. The miner counts patterns (decorators, class definitions) with regular expressions &mdash; fast, free, deterministic. |
| **Provenance** | The origin trail of a fact. Every mined count stores which files produced it, so any number in a rewritten bullet can be traced back to real code. |
| **Regression (ATS sense)** | A rewrite that scores worse than the original on some dimension &mdash; e.g. losing all concrete numbers costs quantification points. |
| **Constrained retry** | Re-asking the model with the failure named explicitly ("your rewrite lost all numbers; use only these provable ones") instead of hoping a second attempt is better by luck. |

---

## Phase 13 &mdash; Robustness & Provider Hardening

<details open>
<summary><strong>What problem does this solve?</strong></summary>

Three real failures observed in live smoke tests, each silently degrading
the product:

1. Lite-tier models (gemini flash-lite) sometimes wrap their JSON verdicts
   in markdown fences or use slightly different shapes &mdash; those claims
   fell back to "plausible &mdash; could not be parsed" instead of getting
   real verdicts.
2. Four of seven rewrites never made it into the output `.tex` because the
   replacement relied on fuzzy text matching &mdash; and the skills rows in
   the resume aren't `\item` lines at all, so the matcher couldn't even see
   them. Improved bullets were generated, paid for, and then dropped.
3. The only free path to a strong model was local Ollama &mdash; but several
   hosts serve strong open models (like gpt-oss-20b) behind OpenAI-compatible
   APIs, unreachable without a base-URL override.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### Loose JSON parsing (`llm/json_utils.py`)

`parse_json_loose()` strips markdown fences and surrounding prose, then
falls back to extracting the outermost `{...}`/`[...]` block. It recovers
JSON that's genuinely there and raises when it isn't &mdash; the honest
"could not be parsed" fallback still exists for true garbage. Used by the
verifier (single + batch), the rewriter, and the keyword-gap extractor.

### Batch verdict normalization (`verify/verifier.py`)

`_parse_batch_verdicts()` accepts every shape lite models actually return:
the canonical `{"verdicts": [{"index": 1, ...}]}`, dict-keyed variants
(`{"verdicts": {"1": "verified"}}`), bare top-level lists, single-object
responses, string indices, missing indices (positional fallback), and
entries keyed by claim name instead of index. Unknown verdict words coerce
to "unsupported" (fail-safe), and anything unrecognizable stays absent so
the honest per-claim fallback applies. It never guesses.

### Identity-based TeX replacement (the big one)

The parser has always known each bullet's **raw TeX** &mdash; the literal
source text. Phase 13 threads it through the whole pipeline:
`ResumeBullet.raw_tex` &rarr; `Claim.bullet_raw` &rarr;
`RewriteResult.original_raw` &rarr; `rewrite_tex()`.

Replacement is now two passes:
1. **Identity pass**: `tex.find(raw)` &mdash; the raw text came from this
   exact file, so an exact find pinpoints the bullet, whether it's an
   `\item` or a bare `onecolentry` skills row. Ambiguous raws (text that
   appears twice) are deliberately skipped rather than guessed.
2. **Fuzzy pass**: the old normalized-text matching over `\item` spans,
   kept for externally supplied rewrites.

One parser bug had to fall for this to work: standalone `onecolentry`
blocks (the skills rows) were parsed into heading-only entries that threw
the raw TeX away, and `all_items` then faked `raw_tex` from the *cleaned*
text &mdash; which never matches the file. The parser now preserves
`heading_raw` and the synthesis uses it. Validated against the real
resume: the exact five skills rows that were skipped in the live run now
replace 5/5 with 0 skipped.

### OpenAI-compatible endpoints (`OPENAI_BASE_URL`)

One config variable points the existing OpenAI adapter at any
OpenAI-compatible API &mdash; Groq, OpenRouter, or a local inference
server. No default value (leaving it unset means the official OpenAI
API), key still comes from the user: pure BYOK. This is the practical
"strong free model" path &mdash; hosted gpt-oss-20b through a stable API
instead of Colab tunnel hacks.

</details>

<details open>
<summary><strong>What breaks without this?</strong></summary>

Without parser hardening, verdict quality silently depends on which model
the user picked &mdash; lite models produce mushy "plausible" walls not
because the evidence is weak but because a JSON fence broke parsing.
Without identity replacement, the tool bills the user for rewrites it then
drops on the floor &mdash; the worst kind of bug, invisible unless you
diff the output file. Without the base-URL escape hatch, users without
paid keys and without a beefy machine have no path to a strong model.

</details>

<details open>
<summary><strong>Concrete example</strong></summary>

Before (live smoke test):
```
Generating optimized .tex file...
  Replacements: 3
  Skipped: 4 (could not match to TeX source)
```

After (same resume, same rewrites, identity threading):
```
  replacements: 5, skipped: 0
```

And a fenced verdict that used to fail:
```
```json
{"verdicts": [{"index": "1", "verdict": "verified", "explanation": "..."}]}
```
```
&rarr; parsed fine now (fence stripped, string index accepted).

</details>

### New terms

| Term | Definition |
|------|-----------|
| **Markdown fence** | The triple-backtick block models wrap code in (```` ```json ... ``` ````). Valid JSON inside, unparseable as-is. |
| **Identity replacement** | Locating a bullet by its literal source text (carried through the pipeline) instead of guessing by similarity. Exact, deterministic, and refuses ambiguity. |
| **OpenAI-compatible API** | Many inference hosts copy OpenAI's request/response format, so one client works against all of them by changing only the base URL. |

---

## Phase 14 &mdash; Defense Dossier & Readiness Tracking

<details open>
<summary><strong>What problem does this solve?</strong></summary>

Everything before this phase produces *judgments* — verified/unsupported,
held up/didn't. But the night before a placement interview, a student
doesn't need judgments, they need a **study document**: what will they ask
me, what does my code actually prove, and where did I stumble last time?
And across weeks of prep, they need one number that answers "am I getting
better?" — which is impossible when every AMA session evaporates on exit.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### The Defense Dossier (`prep/dossier.py`, `receipts dossier`)

One command assembles everything the pipeline already computes into a
single markdown file. Per bullet:

- the **worst verdict** across its claims, with a claim-by-claim breakdown
- the **exact evidence** — file paths, artifact names, line ranges from the KB
- **2-3 likely interviewer questions** — one LLM call per bullet, with the
  rule that if a claim was unsupported, at least one question must attack
  exactly that weak spot (because a real interviewer will)
- a **strong honest model answer** grounded ONLY in the bullet + evidence —
  it demonstrates how to answer without overclaiming
- a **drill note** if a past mock-interview session failed on this bullet

Bullets are sorted weakest-first inside each section — that's the study
order. The whole document costs one LLM call per bullet; the rest is
assembly of data verification already produced.

### Readiness Tracking (`prep/readiness.py`, `receipts readiness`)

AMA sessions now persist to `~/.receipts/readiness.db` (SQLite, next to
the token ledger). Every round stores its section, bullet, question,
answers, verdict, and whether it held up. On top of that:

- `receipts readiness` lists sessions oldest-to-newest with held-up
  ratios, shows the latest-vs-previous trend (+/- points), renders
  per-section bars, and recommends the weakest section to drill next.
- The AMA itself prints the trend right after saving ("Held-up rate: 67%
  (+17 pts vs previous session)").
- `--no-save` opts out; saving is the default because the data is what
  makes the dossier's drill notes and the trend possible.
- The dossier reads this database: bullets you fumbled in past mock
  interviews get a "⚠ Drill this" note with the actual assessment.

### Round Presets (`--style service|product|startup`)

The section-aware question prompts gain a style modifier that matches the
kind of round the student is preparing for:

- **service** (TCS/Infosys-type): fundamentals, "explain your project
  simply", answerable without whiteboarding.
- **product**: architecture trade-offs, "why this over the alternative",
  "what breaks at 10x load".
- **startup**: ownership and shipping — "what did you cut to ship, and
  how would you fix it with more time".

Styles compose with the section prompts (a product-style experience
question still uses STAR format) and unknown styles are ignored rather
than crashing.

</details>

<details open>
<summary><strong>What breaks without this?</strong></summary>

Without the dossier, the tool's insight dies in the terminal scrollback —
the student reruns verification the night before instead of studying a
document. Without persistence, mock-interview practice has no memory:
you can't know if you're improving, and the tool can't remind you that
you fumbled the latency question twice already. Without round presets,
one questioning style has to fit a TCS panel and a startup founder — it
fits neither.

</details>

<details open>
<summary><strong>Concrete example</strong></summary>

Real output from the live smoke test (One More Light codebase):

```
$ receipts dossier resume.tex ../one-more-light --entry "one more light"
Building dossier (one LLM call per bullet)...
  bullet 1/8 ... bullet 8/8
Dossier written: dossier.md
  Study the 7 UNSUPPORTED bullet(s) first
```

The dossier's question for the sub-2s latency bullet:
> "What specific performance benchmarks did you record for your RAG
> pipeline, and how did you measure that 'sub-2 s' first-token latency?"

That's exactly the question a good interviewer asks — and exactly the
claim the verifier flagged as unsupported.

```
$ receipts ama resume.tex ../one-more-light --rounds 1 --style product
Q: How did you manage the trade-off between semantic search accuracy and
   latency, specifically regarding the embedding model choice and vector
   index configuration...
  Held up: correctly identified the HNSW trade-off...
Session saved — run 'receipts readiness' to track progress.

$ receipts readiness
  2026-07-13 10:33  ISHAAN SHARMA   1/1 held up (100%)
  Latest session by section:
    Projects                 1/1  [##########]
```

</details>

### New terms

| Term | Definition |
|------|-----------|
| **Defense dossier** | A per-bullet study document: verdict, evidence, likely questions, grounded answers, and past stumbles — the interview-prep artifact, not a report. |
| **Readiness ratio** | Held-up rounds ÷ total rounds in a mock-interview session. Tracked across sessions, it answers "am I improving?" |
| **Round preset** | A prompt modifier matching the interview style of a company type — service (fundamentals), product (trade-offs), startup (ownership). |

---

## Phase 15 &mdash; Multi-Repo Verification

<details open>
<summary><strong>What problem does this solve?</strong></summary>

A resume lists 2&ndash;5 projects, but a knowledge base holds ONE codebase.
With a single KB, every other project's claims came back "unsupported"
for the wrong reason &mdash; not because the claims were false, but because
that project's code was never ingested. The very first full-resume smoke
test showed this: a wall of misleading red. Entry scoping (Phase 12-era)
dodged the problem by verifying one project at a time; Phase 15 solves it
by letting each entry have its own codebase.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### The mapping (`--map`, `verify/router.py`)

```
receipts verify resume.tex --map "one more light=../oml" --map "receipts=." --all
```

Each `--map "entry substring=path"` pairs a resume entry with an ingested
codebase. `KBRouter` opens each mapping's knowledge base and routes every
bullet's claims by matching the entry heading (case-insensitive substring,
same semantics as `--entry`).

### Routing rules

- **Mapped entry** &rarr; verified against that repo's KB, exactly like a
  single-repo run (batched, evidence-gated, honest).
- **Skills sections** &rarr; searched across ALL mapped KBs through a
  `MultiKB` facade that merges the best evidence from every repo and
  prefixes each citation with its repo name (`[oml] backend/app/main.py`).
  A skill is demonstrated if ANY of your projects uses it.
- **Unmapped entry** &rarr; classified `plausible` with "No codebase mapped
  for this entry &mdash; claim is plausible but unverifiable. Map one with
  --map to verify it." Zero LLM calls, zero embeddings &mdash; being honest
  about missing evidence costs nothing.
- Education/certs keep their existing short-circuit; nothing regresses.

### The MultiKB facade

Rather than teaching the verifier about multiple KBs, `MultiKB` implements
the same `search()`/`count()` surface as a single `KnowledgeBase`: it
queries every repo, merges results sorted by vector distance, and keeps
the top-k. The verifier can't tell the difference &mdash; which means the
batching, the evidence gate, and every honesty rule apply unchanged.

</details>

<details open>
<summary><strong>What breaks without this?</strong></summary>

Without routing, the tool actively misleads on any resume with more than
one project: real claims about project B read "unsupported" because only
project A was ingested, and the student either distrusts the tool or
(worse) deletes true bullets. With routing, "unsupported" regains its
meaning: the code was checked and the evidence isn't there.

</details>

<details open>
<summary><strong>Concrete example</strong></summary>

Live run over the FULL resume (110 claims) with one mapping:

```
$ receipts verify resume.tex --map "one more light=../one-more-light" --all
Entry → codebase mapping:
  "one more light" → ../one-more-light
  (skills claims check across all mapped codebases)
Results: 33 verified, 59 plausible, 18 unsupported
```

The One More Light bullets got real verdicts against its KB. The other
project's claims all read:

> No codebase mapped for this entry — claim is plausible but unverifiable.
> Map one with --map to verify it.

&mdash; and consumed zero tokens. Compare with the first-ever full-resume
run, where those same claims drowned the report as false "unsupported".

</details>

### New terms

| Term | Definition |
|------|-----------|
| **Routing** | Sending each bullet's claims to the knowledge base that belongs to its resume entry, instead of forcing one KB to answer for every project. |
| **Facade** | An object exposing the same interface as another so callers need no changes &mdash; `MultiKB` looks like one `KnowledgeBase` but fans searches out to many. |

---

## Phase 16 &mdash; Model Answers Everywhere

<details open>
<summary><strong>What problem does this solve?</strong></summary>

The mock interview would ask you a question, take your answer, ask a
follow-up, judge whether you held up &mdash; and then move on. It never
told you what a *good* answer would have been. You'd walk away knowing you
fumbled the question about your RAG pipeline, but not what you should have
said. That's half a study tool: it finds your weak spots but doesn't close
the loop by teaching you the answer.

The dossier had the same gap in miniature. It listed 2&ndash;3 likely
questions per bullet but only wrote ONE model answer &mdash; for the first
question. Questions 2 and 3 were left hanging.

Phase 16 makes the tool actually *teach*: every AMA round reveals a strong,
honest answer after grading you, that answer gets saved so you can review
it later, and the dossier writes one grounded answer under every question.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### The reveal (`ama/interviewer.py::generate_model_answer`)

After the interviewer judges your answer, one more LLM call generates the
answer you *should* have given. The key design choice is where it gets its
facts: **only from the code evidence already retrieved for that bullet.**
When you were quizzed on a bullet, the verifier had already pulled the
most-relevant code chunks from the knowledge base to decide its verdict.
Those same chunks are still in memory, so the model answer is built from
them with zero new searching &mdash; and, critically, it can only say what
the code actually shows.

There are two prompts, and which one fires is the whole point:

- **Evidence exists** &rarr; the answer is grounded in the retrieved code:
  "I built `create_app()` in `main.py` using FastAPI()." It references real
  files and functions and is forbidden from inventing numbers or features.
- **No evidence** (an unsupported claim, or a non-code section like work
  experience) &rarr; the prompt switches to *honest-reframe* mode: it coaches
  you to answer credibly **without fabricating** evidence you don't have.
  It never pretends there's proof where there isn't &mdash; the same honesty
  rule the verifier lives by.

This is the honesty constraint applied to a new surface. A resume chatbot
would happily invent an impressive answer for a claim with no backing.
Receipts refuses: if the code can't prove it, the "model answer" is about
how to be honest, not how to bluff.

### Persisting it (`prep/readiness.py`)

The reveal is only useful if you can review it later, so the `rounds` table
in `~/.receipts/readiness.db` gained a `model_answer` column. Now
`receipts readiness` shows, under each recent stumble, the better answer you
should have given &mdash; a targeted study list built from your own failures.

The tricky part is that people already have `readiness.db` files from before
this column existed. Dropping the table would erase their history. Instead
there's an **additive migration**: on startup the store runs
`PRAGMA table_info(rounds)`, and if `model_answer` is missing it runs
`ALTER TABLE ... ADD COLUMN model_answer TEXT NOT NULL DEFAULT ''`. Old
databases upgrade silently, old rows read the new field as an empty string,
and nothing is lost.

### The dossier upgrade (`prep/dossier.py`)

The dossier's prompt contract changed from `"model_answer"` (one string) to
`"model_answers"` (a list, one per question). The renderer now prints each
answer as an indented blockquote directly beneath its question:

```
**Questions to expect:**
1. How did you structure the routers?

   > I used APIRouter per domain, mounted in main.py.

2. Why FastAPI over Flask?

   > FastAPI gives async and Pydantic validation out of the box.
```

Because a small local model sometimes still returns a single `model_answer`
or a list of the wrong length, the parser is defensive: it accepts the old
single-answer shape for back-compat, then pads short lists and trims long
ones so answers always line up one-to-one with questions.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

You'd have a tool that's very good at telling you you're wrong and useless
at telling you what's right. In interview prep that's the worst combination
&mdash; it builds anxiety without building skill. The whole pitch is "drill
on your actual code"; drilling without an answer key is just a quiz that
never shows the solutions. Phase 16 is what turns the assessment into
actual learning.

And the honest-reframe branch is what keeps it from becoming a liar. Without
it, the easiest way to "give a model answer" for an unsupported claim would
be to invent one &mdash; which would train you to confidently defend things
your code doesn't back up. That's the exact failure mode this project exists
to prevent, so the model-answer feature has to refuse it too.

</details>

<details open>
<summary><strong>One concrete example</strong></summary>

You're drilled on: *"Led a team of 5 engineers"* (work experience, no
codebase). You mumble something vague. The interviewer marks it "did not
hold up." Then:

> **A strong, honest answer:** I coordinated daily standups and split the
> work across the five of us by feature area &mdash; I owned the API layer
> while pairing with two juniors on the frontend. I can't point to a commit
> graph for this since it was a private repo, but I can walk through how we
> divided ownership and handled blockers.

Notice what it did *not* do: it didn't invent a GitHub contributor count or
a sprint-velocity metric. There's no code to prove those, so it coaches you
to speak to the claim honestly instead. Later, `receipts readiness` shows
that same answer under the stumble so you can rehearse it.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **Additive migration** | Upgrading a database's shape by only *adding* to it (a new column with a default), so existing data and older code keep working. The opposite of a destructive migration that drops or rewrites data. |
| **Honest-reframe** | The fallback the model-answer generator uses when there's no evidence: coach the candidate to answer credibly without fabricating proof, rather than inventing an impressive-sounding lie. |
| **Grounding** | Restricting what the model may claim to only what's in the provided evidence &mdash; the model answer can cite `main.py` because that chunk was retrieved, and cannot cite anything that wasn't. |

</details>

---

## Phase 17 &mdash; The Complete Slash-Command Palette

<details open>
<summary><strong>What problem does this solve?</strong></summary>

The interactive REPL (`receipts interactive`) is the forgiving front door
for people who don't want to memorize CLI flags &mdash; but it only covered
about two-thirds of the tool. Six commands (`check`, `setup`, `tui`,
`export`, `ledger`, `dashboard`) existed *only* as CLI invocations. Worse,
typing `/check` in the REPL fuzzy-matched to `check-resume` (an alias of
/verify) and started a completely different flow than the CLI's `check`
&mdash; the same word meant two different things depending on which door
you walked in through. Phase 17 closes the gap: every CLI subcommand now
has a slash equivalent, so the REPL is a complete interface, not a sampler.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### Same pattern, six more commands (`interactive/repl.py`)

Each new command is one `@_register(name, aliases, help_text)` decorated
handler &mdash; the exact registry pattern the existing ten used. The
handlers gather inputs with the existing `_prompt*` helpers and then call
the *same backend functions the CLI calls*, so there is exactly one
implementation of each behavior with two doors into it:

- **/check** (`c`) &mdash; provider connectivity check. Because "check" is
  now an exact registry key, it no longer fuzzy-falls into `check-resume`.
- **/setup** (`init`, `configure`) &mdash; runs the first-time wizard;
  Ctrl-C mid-wizard prints "Setup cancelled" instead of crashing the REPL.
- **/tui** (`t`) &mdash; prompts resume + codebase, then launches the
  Textual verify app, reusing the CLI's own entry picker so you get the
  same "which entries match this codebase?" list.
- **/export** (`e`, `pdf`) &mdash; converts a `.md` or `.tex` to PDF. Takes
  the path inline too: `/export dossier.md`.
- **/ledger** (`l`, `tokens`, `spend`) &mdash; asks "lifetime or last
  session?" and shows the corresponding totals.
- **/dashboard** (`dash`) &mdash; launches the one-screen status TUI.

One subtlety: typer command functions can't always be called like normal
Python functions. Their parameter defaults are `OptionInfo` marker objects
that typer resolves only when invoked through the CLI parser. Call
`export("file.md")` naively and `output` would be an `OptionInfo`, not
`None`. The REPL handlers therefore pass **every** parameter explicitly.

### The bug this phase flushed out

Wiring /ledger exposed that the CLI's `--session` flag was declared but
**never read** &mdash; `receipts ledger --session` silently showed lifetime
totals. The fix needed a design decision: "current session" is meaningless
in a fresh process (each CLI run IS its own session, so the current one is
always empty). The useful question is *"what did my last run cost?"* &mdash;
so `TokenLedger` gained `last_session_summary()`, which finds the most
recent session id in the database and aggregates just its rows. Both the
CLI flag and /ledger now share it.

### Honesty in the small things

The REPL hardcodes the evidence threshold at 0.5 where the CLI exposes
`--threshold`. Phase 17 keeps the default (right for beginners) but stops
hiding it: /help now says so and points at the CLI flag. A tool whose whole
pitch is honesty shouldn't have silent knobs.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

Two interfaces that each cover part of the tool are worse than one that
covers all of it &mdash; users have to remember which door has which room.
The /check collision was the sharp edge: a user typing the same command
name got a connectivity check in one interface and a resume verification
in the other. And the dead `--session` flag is the kind of thing that
erodes trust in everything else the tool prints: if `--session` silently
lies, why believe the verdicts?

</details>

<details open>
<summary><strong>One concrete example</strong></summary>

A scripted REPL session, straight from the smoke test:

```
receipts> /check
Configured provider: ollama
Chat model:  gpt-oss:20b
OK - provider 'ollama' is ready.

receipts> /ledger        (answering "s" for last session)
Most recent session
  Session id:    74d7c222f8e6
  LLM calls:     42
  Input tokens:  45,977

receipts> /export dossier.md
PDF written: dossier.pdf (via xhtml2pdf)

receipts> /legder        (typo!)
  Lifetime or last session? (l/s):
```

Note the last line: `/legder` isn't a command, but the fuzzy matcher
(difflib, cutoff 0.5) resolved it to /ledger and just ran it &mdash; the
"forgiving on typos" promise from Phase 11, now covering every command.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **OptionInfo** | The placeholder object typer stores as a parameter default. The CLI parser swaps it for the real value at invocation; calling the function directly from Python leaves it in place, which is why the REPL passes every argument explicitly. |
| **Fuzzy matching** | Resolving near-miss input ("legder") to the closest known command using string similarity (difflib) instead of failing with "unknown command". |

</details>

---

## Phase 18 &mdash; Scale Provisioning: Large Multi-Source Knowledge Bases

<details open>
<summary><strong>What problem does this solve?</strong></summary>

Everything so far was tuned on a ~330-artifact corpus from one project. A
real user ingests more: several project repos, a work-experience codebase,
whatever they can point the tool at &mdash; and the knowledge base crosses
1,000 artifacts. Three things degrade at that scale, and none of them is
the vector store (Chroma handles millions of vectors; the RAG design means
the LLM only ever sees the top few retrieved chunks regardless of corpus
size):

1. **The ingest budget was dumb.** A fixed 100k-token cap, spent greedily
   in directory-walk order &mdash; alphabetically early files ate the budget
   and whatever came later got dropped. Measured on one-more-light: the old
   default was silently cutting **46 artifacts** because the corpus is
   actually ~130k tokens.
2. **Every re-ingest re-embedded everything.** Fix one typo, wait through
   the full embed again.
3. **A bigger, mixed corpus makes retrieval *more credulous*.** Evidence
   from the wrong project can look similar enough to "verify" a claim it
   has nothing to do with &mdash; the exact failure this tool exists to
   prevent.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### 18A &mdash; Auto-scaled budget + importance allocation (`ingest/artifact_extractor.py`)

Extraction is now two-phase. Phase 1 collects *every* candidate artifact
(no budget gate). Phase 2 decides what fits:

- **Auto budget** (the new default, `--budget` to override): keep the whole
  corpus up to a 1M-token ceiling. Most repos never hit it &mdash;
  one-more-light's ~130k tokens now ingest completely.
- **Importance allocation** when the corpus exceeds the budget: parsed code
  (functions/classes) is tier 0, whole-file excerpts (configs, docs) are
  tier 1, and within each tier the budget is dealt **round-robin across
  top-level directories** &mdash; one giant folder can no longer starve the
  others, and a big README can no longer starve the actual code.
- **No silent truncation**: drops are counted per directory and reported
  ("12 artifacts (~8,400 tokens) dropped: backend/ 7, docs/ 5"), with the
  full corpus size so the user knows exactly what raising the budget buys.

### 18B &mdash; Incremental sync (`verify/kb.py::sync_artifacts`)

Every chunk's metadata now carries a **content hash** (a fingerprint of its
code). On re-ingest, the KB compares fingerprints: new artifacts are
embedded, changed ones re-embedded, unchanged ones **skipped entirely**,
and artifacts that no longer exist in the code are deleted as stale.
Measured on one-more-light: full ingest **338 seconds &rarr; no-op
re-ingest 4.4 seconds** (374/374 skipped). Long first-time ingests now
print a live ETA ("embedded 672/787 &mdash; ETA 0:45") so a 1,000-artifact
embed doesn't look like a hang.

### 18C &mdash; Source labels + filtered retrieval (measured, not hand-waved)

Every chunk is stamped with the **source** it was ingested from, and
`KnowledgeBase.search(..., source=...)` can filter retrieval to one source.
Then the threat was measured for real: both local repos (one-more-light,
374 chunks; this project, 787 chunks) merged into one 1,161-chunk corpus,
and the resume's 14 Projects-section claims run against it:

| | wrong-source evidence under the 0.5 threshold |
|---|---|
| Unfiltered | **12 of 14 claims (86%)** &mdash; 21 bad hits, median distance 0.384 |
| With source filter | **0** |

The median wrong-source distance (0.384) sits comfortably *below* the 0.5
relevance threshold &mdash; meaning **no threshold tuning can fix this**.
Two Python/FastAPI/RAG projects simply look alike to an embedding model.
Isolation has to come from metadata, which is why per-source KBs (Phase 15)
stay the default and any future merged corpus must pass the source filter.

### 18D &mdash; Non-code sections stay honest at any scale

The education/certification "plausible" short-circuit fires **before any
retrieval** &mdash; a regression test now proves it with a poisoned KB stub
that fails the test if verification ever searches it. A 100,000-artifact
corpus can never fabricate code evidence for a GPA.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

At small scale, nothing &mdash; which is exactly why these bugs survive.
At 1,000+ artifacts: the budget cuts arbitrary alphabetical-order slices of
your code (so verdicts say "Unsupported" about code that exists but never
got embedded), every small edit costs a full re-embed (so users stop
re-ingesting, and verdicts run against stale code), and mixed corpora make
the verifier *more* gullible as they grow &mdash; an 86% cross-contamination
rate means a bigger KB would hand out false "Verified" stamps by accident.
Scale must never buy credulity; that's the honesty constraint applied to
infrastructure.

</details>

<details open>
<summary><strong>One concrete example</strong></summary>

The live re-ingest, verbatim:

```
RUN 1 (first ingest under 18): 46 new, 328 changed, 0 unchanged — 374 artifacts
RUN 1 took 338.1s

RUN 2 (nothing edited):        0 new, 0 changed, 374 unchanged (embedding skipped)
RUN 2 took 4.4s
```

Two things hiding in that output: the "46 new" is the code the old fixed
budget had been silently dropping all along (auto-budget recovered it),
and the 77&times; speedup is the content-hash sync at work.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **Content hash** | A short fingerprint computed from a chunk's code. If the code changes, the fingerprint changes &mdash; comparing fingerprints tells the sync exactly which chunks need re-embedding. |
| **Round-robin allocation** | Taking turns: one artifact from each top-level directory in rotation until the budget runs out, instead of letting whichever directory sorts first consume everything. |
| **Cross-source contamination** | Evidence retrieved from project B while verifying a claim about project A. Looks like proof, isn't &mdash; the measured 86% rate on a merged corpus is why retrieval must filter by source. |
| **Metadata filtering** | Restricting a vector search with exact-match conditions on stored fields (here: `source`) &mdash; applied *before* similarity ranking, so wrong-source chunks can't compete at all. |

</details>

---

## Phase 19 &mdash; Remote Sources: GitHub-First Ingestion & JD-by-URL

<details open>
<summary><strong>What problem does this solve?</strong></summary>

`receipts ingest <github-url>` technically worked before this phase — it
cloned, embedded, and cleaned up. But the knowledge base it produced was
keyed by the *random temp directory* the clone landed in, so the moment the
clone was deleted, nothing could ever address that KB again. Every URL
ingest orphaned a new KB; verify/ama/dossier could only accept local
folders. Remote repos were second-class citizens in a tool whose users
keep half their projects on GitHub.

Separately: every JD had to be hand-copied into a text file before
`--jd` could use it, and private repos couldn't be ingested at all.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### 19A &mdash; Durable KB identity + the manifest

Two pieces make a URL as good as a folder:

- **Canonical URL identity** (`ingest/git_source.py`): every spelling of a
  repo — `https://github.com/Owner/Repo.git`, `git@github.com:Owner/Repo`,
  trailing slash, embedded credentials — reduces to one canonical form
  (`github.com/Owner/Repo`), and the KB directory is derived from *that*:
  `~/.receipts/kb/Owner_Repo_<hash8>`. Same repo, any spelling, same KB.
  Credentials are stripped before anything is hashed or stored.
- **The manifest** (`ingest/manifest.py`, `~/.receipts/kb/manifest.json`):
  every successful ingest — local or remote — records
  *source → KB dir → alias*. From then on, `verify`, `tui`, `ama`,
  `dossier`, `rewrite`, and `--map` accept the alias (`pallets/itsdangerous`,
  `one-more-light`) or the URL anywhere they accepted a folder. An unknown
  spec fails with the list of known aliases, not a stack trace.

The best part is what it composes with: re-ingesting a URL clones fresh,
but the artifacts hash identically, so Phase 18's incremental sync skips
everything. Measured live: first URL ingest 52.4s, re-ingest **5.8s**
(79/79 embeddings skipped) — a fresh clone, but zero re-embedding.

`rewrite` is the one command that genuinely needs files, not just a KB (it
mines code metrics and git history from the working tree) — so for a URL it
transparently clones *with full history* for the duration of the run, while
the KB stays keyed by the URL.

### 19B &mdash; Private repos, branches, history

- `GITHUB_TOKEN` env var, BYOK-style: read at clone time, injected into the
  HTTPS URL for that one git process, never stored anywhere — and scrubbed
  from every error message, because a failed clone's stderr echoes the URL
  it was given. The no-token failure message tells private-repo users
  exactly which env var to set.
- `--branch` clones a specific branch or tag.
- `--full-history` disables the default shallow clone. This matters because
  depth=1 *erases history*: the offline test proves a 3-commit repo clones
  as 1 commit shallow, 3 with the flag — and commit-timespan/contributor
  evidence (Phase 12B) needs those commits.

### 19C &mdash; JD from a URL

`--jd-url` on `verify`, `rewrite`, and `score`. One stdlib HTTP GET (no new
dependency), an HTML-parser subclass that keeps visible text and drops
script/style/noscript, and the result cached to `~/.receipts/jd/` before
flowing into the exact same code paths `--jd` uses. The honesty rule shows
up as failure design: HTTP 403/429/999 → "the site is blocking automated
access"; a page with almost no text (a JS-rendered shell) → "probably bot
protection" — both end with *copy the JD into a file and pass --jd*.
Never a crash, never a silently empty gap analysis.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

The URL feature would keep quietly lying: it *looked* like remote ingestion
worked, but the KB it built was unreachable garbage — the worst kind of
feature, one that wastes the user's embedding time and then gaslights them
("Knowledge base is empty. Run 'receipts ingest' first." — you just did).
Without token scrubbing, a failed clone would print the user's personal
access token into their terminal and shell history. And without the
bot-block fallback, `--jd-url` against LinkedIn would either crash or —
worse — feed an empty JD into the gap analysis and report nonsense
confidently.

</details>

<details open>
<summary><strong>One concrete example</strong></summary>

The live run, verbatim:

```
$ receipts ingest https://github.com/pallets/itsdangerous
Knowledge base: 79 new ... — 79 artifact(s) in ~\.receipts\kb\pallets_itsdangerous_0eed211a
Registered alias 'pallets/itsdangerous' — use it (or the URL) anywhere a
codebase folder is accepted.                                   (52.4s)

$ receipts ingest https://github.com/pallets/itsdangerous      # again
Knowledge base: 0 new, 0 changed, 79 unchanged (embedding skipped) (5.8s)

$ receipts verify resume.tex pallets/itsdangerous --all        # by ALIAS
Verifying ... against the knowledge base ...

$ receipts verify resume.tex not-a-thing --all
'not-a-thing' is not a folder, a git URL, or a known alias.
  Known sources: pallets/itsdangerous, receipts-cli, one-more-light
```

The KB directory name says it all: `pallets_itsdangerous_0eed211a` — the
repo's identity, not a temp path's.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **Canonical URL** | One agreed-upon spelling for a repo URL, computed from any variant. Hashing the canonical form (instead of whatever the user typed) is what makes the KB identity stable. |
| **Manifest** | A small JSON registry mapping every ingested source to its KB directory and alias — the tool's memory of what it has indexed. |
| **Shallow clone** | A git clone with `depth=1`: just the latest snapshot, no history. Fast and small, but commit-date/contributor evidence needs the history back (`--full-history`). |
| **Token scrubbing** | Deleting a secret from any text (errors, logs) before it can be displayed — required because git error messages echo the URL, and the URL carries the injected token. |

</details>

---

## Phase 20 &mdash; Universal Language Coverage (Extraction Parity)

<details open>
<summary><strong>What problem does this solve?</strong></summary>

The product promise is "verify claims against your codebase" — with no fine
print about which language the codebase is written in. But the extractor
produced real function/class-level evidence for exactly five extensions
(.py .js .jsx .ts .tsx). Every other language fell back to a plain-text
excerpt of the file head — and in most compiled/JVM languages the file head
is import boilerplate. So a Go or Java user got "Unsupported" verdicts
caused by *missing evidence*, not false claims. An honesty bug: the tool
looked like it had checked when it had barely been able to read.

Phase 20 brings ten more languages to parity — Java, Kotlin, Go, Rust, C,
C++, C#, PHP, Ruby, Swift — chosen by usage share, not by any one resume.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### Probe first, code second

The project's ground rule is "never guess API details" — and tree-sitter
grammar node types are exactly the kind of thing memory gets wrong. So
before writing any extraction code, every grammar was **probed**: parse a
real snippet with the installed language pack, print the actual node types
and whether the `name` field works. The probes caught real surprises that
guessing would have shipped broken:

- Kotlin has **no** `name` field on its definitions — names live in
  `simple_identifier` / `type_identifier` children.
- Go's type names sit on the inner `type_spec`, not the declaration.
- Swift parses `struct`, `enum`, and even `extension` all as
  `class_declaration`.
- C# and C++ nest everything inside namespace nodes — a naive top-level
  walk sees one namespace and nothing else.
- The Rust grammar **crashed the process at teardown on Windows** —
  live confirmation of why tree-sitter stays disabled on this platform.

### Two extraction paths per language

- **tree-sitter (Linux/macOS)**: a per-grammar map of probe-verified node
  types → artifact kinds, a name extractor that falls back to
  identifier-ish children for grammars without `name` fields, and one
  verified level of recursion into C#/C++ namespaces so a block namespace
  yields its classes instead of one namespace-sized blob. Validated
  end-to-end: all ten languages extract the expected artifact through the
  real tree-sitter path.
- **regex signatures (all platforms, the only path on Windows)**: each
  language gets patterns for its definition keywords (`fun`, `func`, `fn`,
  `class`, `trait`, `impl`, Go's method receivers, C's column-zero function
  signatures…). All patterns' matches merge, sort by position, and the text
  slices from one definition to the next — so a class artifact naturally
  spans its methods, exactly like the Python behavior.

### Smarter fallback for everything else

Languages still without patterns (say, Scala) no longer excerpt the import
block: the fallback skips the contiguous run of import/package/require
lines at the file head before excerpting, and the cap rose from 100 to 150
lines. The skip is deliberately narrow — comment markers are NOT treated
as boilerplate, so a README's title or a license header survives.

### The parity test — no language privileged

One parametrized test, same shape for all ten languages: the fixture file
must produce a definition-level artifact (kind != "file", language !=
"text"), and a claim that is true of the fixture must reach the LLM with
that artifact as evidence. Twenty tests from one table; adding language
eleven means adding one fixture row.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

Every non-Python/JS user would experience the tool as broken in the worst
possible way: confidently wrong. "Unsupported" is supposed to mean "your
code doesn't back this claim" — for a Kotlin repo it actually meant "I
never really read your code." A verification tool that penalizes users by
programming language isn't just incomplete, it's dishonest by accident,
and no amount of retrieval cleverness downstream can recover evidence the
extractor never produced.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **Grammar probe** | Parsing a known snippet and printing the tree's actual node types before writing code against them — turning "I think the node is called class_declaration" into "I checked, and it is (except in Swift)." |
| **Extraction parity** | Every supported language produces the same *quality* of evidence — named functions/classes with line spans — not merely "the file was included somehow." |
| **Signature regex** | A pattern matching the first line of a definition (`pub fn name(`, `class Name {`). Less precise than a parser, but crash-proof and platform-independent — which is why it's the Windows path. |

</details>

---

## Phase 21 &mdash; TUI Everywhere: The Unified Hub

<details open>
<summary><strong>What problem does this solve?</strong></summary>

By this point seven workflows already had full-screen Textual apps (verify,
AMA, ingest, score, rewrite, dossier, dashboard) &mdash; but they were seven
*separate* apps, and the two screens people check most often between tasks
(readiness trends and the token ledger) had no TUI at all, just printed
text. There was also no consistency contract: each app invented its own
keys. Phase 21 adds the missing data screens and stitches the
zero-argument screens into one shell you can move around without exiting.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### The hub (`tui/hub.py`)

One Textual application, three screens, one set of keys everywhere:
`d` dashboard, `r` readiness, `l` ledger, `g` refresh, `?` help, `q` quit
&mdash; all shown in the footer on every screen, with the status bar
(provider + tokens) docked on each.

- **Dashboard** &mdash; the old status overview (provider, lifetime spend,
  recent sessions), now with hints pointing at the deeper screens.
- **Readiness** &mdash; a real DataTable of sessions (newest first),
  20-character section bars for the latest session, the trend delta, the
  "drill next" recommendation, and recent stumbles *with the Phase 16 model
  answers* under each one.
- **Ledger** &mdash; lifetime and last-session totals plus a per-model
  breakdown table (new `TokenLedger.model_breakdown()`), heaviest models
  first &mdash; the first place you can actually see which model is eating
  your tokens.

### Deep-linking

Each command's `--tui` flag lands directly on its screen:
`receipts readiness --tui` opens the hub on readiness,
`receipts ledger --tui` on the ledger, `receipts dashboard` on the
dashboard. Screens refresh their data every time you switch to them, so
the numbers are never stale.

### The honest scope call

Workflows that take arguments (verify, ama, rewrite, score, dossier,
ingest) keep their dedicated apps behind their own `--tui` flags — they
need a resume path and codebase spec anyway, which the CLI collects
better than an in-app form would. The hub unifies the screens that are
always available with zero arguments. One app was deleted, not added:
the old standalone dashboard, absorbed as the hub's first screen.

### Testing a TUI without a terminal

Textual ships a headless test harness (`App.run_test()`) that drives the
app with a synthetic terminal: the test mounts the hub against *empty*
temp databases, presses `r`, `l`, `g`, `d`, and asserts the right screen
is active after each key. That cold-start case matters — every screen must
render sensibly for a fresh install with no data, not crash.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

Readiness and ledger — the tool's two feedback loops (am I improving? what
am I spending?) — would stay buried in scrollback text while everything
else got a polished screen. And without a bindings contract, every app
teaching different keys makes the whole product feel like seven tools in a
trenchcoat instead of one.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **Screen (Textual)** | A full-window view inside one app. Switching screens swaps the whole display without restarting the program — that's what makes the hub feel like one tool. |
| **Deep link** | Opening the app already on the screen you asked for (`--tui` on a specific command), instead of landing on a home screen and navigating. |
| **Headless test harness** | Running the TUI in a fake terminal inside a test, pressing keys programmatically and asserting on state — UI testing without a human watching. |

</details>

---

## Phase 22 (A + F) &mdash; Hybrid Retrieval & the Calibration Gate

<details open>
<summary><strong>What problem does this solve?</strong></summary>

Retrieval was single-shot dense kNN: embed the claim, take the nearest
chunks by cosine distance, done. Embeddings are great at meaning and bad
at *names* &mdash; "pgvector", "Alembic", "docker-compose" are exact
lexical signals that cosine similarity blurs into fuzz, and resume claims
are full of exactly those names. A claim could fail to find the one file
that proves it because the embedding of "token cost ledger" landed nearer
to some unrelated chunk than to `token_ledger.py`.

And any retrieval upgrade carries a hidden risk for THIS tool: better
recall can also mean more plausible-looking junk reaching the verifier —
a sharper tool that's also more gullible is a net loss. So the upgrade
ships with a gate that measures exactly that.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### 22A &mdash; BM25 + dense + reciprocal rank fusion (`verify/bm25.py`)

Two retrievers now run per query, at zero LLM cost:

- **Dense**: the existing embedding search (unchanged).
- **Sparse**: Okapi BM25 — the classic keyword-ranking algorithm — built
  from scratch (~100 lines, no dependency) over a code-aware tokenizer
  that splits `snake_case` and `camelCase` identifiers into sub-tokens
  while keeping the originals, so "KnowledgeBase" matches "knowledge base".

Their rankings merge with **reciprocal rank fusion**: each document scores
`Σ 1/(60 + rank)` across both lists, so anything high in either list
surfaces and anything high in both surfaces first. Three design choices
carry the honesty story:

1. **The BM25 index is derived from the Chroma collection itself**, built
   lazily in memory and invalidated on every write — there is no second
   index on disk that can drift out of sync with the vectors.
2. **Every fused candidate carries its TRUE cosine distance** — for
   BM25-only finds, the real distance is computed against the stored
   embedding. The verifier's 0.5 evidence threshold therefore gates hybrid
   results exactly as strictly as dense ones: BM25 adds *candidates*, never
   exemptions.
3. **One env toggle** (`RECEIPTS_HYBRID=0`) falls back to dense-only.

### 22F &mdash; the calibration gate, measured on the real KB

Before trusting the upgrade, it was measured against this repo's own
845-artifact KB with real embeddings:

**Recall@5** — 10 claims, each with the file that truly answers it:

| | dense | hybrid |
|---|---|---|
| expected file in top-5 | **8/10** | **10/10** |

The two rescues were exactly the predicted kind: "token cost ledger
logging LLM calls" and "parse LaTeX resume macros" — identifier-heavy
queries where BM25's exact matching beats semantic fuzz.

**Credulity gate** — 6 fabricated claims (Redis, GraphQL, Kubernetes,
React Native, Terraform, Kafka — none used in this repo), counting
evidence chunks that sneak under the 0.5 threshold:

| | dense | hybrid |
|---|---|---|
| false-evidence chunks | 22 | **15** |

The hard rule was "hybrid must not increase this number." It *decreased*
it — stronger true candidates displaced borderline junk from the top-5.
Sharper AND less credulous, which is the only combination allowed to ship.

(The remaining 22x sub-phases — contextual chunk enrichment, hierarchical
corpus summaries, query expansion/HyDE, LLM reranking — are LLM-powered,
individually toggleable upgrades that build on this foundation, each one
required to re-pass this same gate before it ships.)

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

Without 22A: two of every ten true claims failed to surface their own
evidence in this repo's KB — verdicts said "Unsupported" about provable
facts, purely from retrieval misses. Without 22F: no way to know whether
any retrieval change makes the verifier more gullible; upgrades would ship
on vibes, and the fabricated-claim measurements show borderline evidence
sits at distance 0.42–0.50 — close enough that an unmeasured change could
silently tip false claims into "Verified". The gate turns "trust me, it's
better" into a number.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **BM25** | A decades-old, battle-tested keyword-ranking formula: rewards documents containing the query's exact terms, weighted by how rare each term is and normalized by document length. |
| **Sparse vs dense retrieval** | Sparse = matching exact words (BM25); dense = matching meanings (embeddings). Each catches what the other misses, which is why hybrid beats either alone. |
| **Reciprocal rank fusion (RRF)** | Merging two ranked lists by summing 1/(60+rank) per document — a robust way to combine rankings without needing their scores to be comparable. |
| **Recall@5** | Of the queries where a correct answer exists, the fraction whose correct answer appears in the top 5 results. |
| **Calibration gate** | A measured pass/fail rule for shipping changes: here, "the false-evidence count must not rise." Turns honesty from a principle into a regression test. |

</details>

---

## Phase 22 (B&ndash;E) &mdash; The LLM-Powered Retrieval Layers, and the Gate's First Catch

<details open>
<summary><strong>What problem does this solve?</strong></summary>

Hybrid retrieval (22A) fixed the exact-identifier blind spot. Four more
upgrades from the current retrieval state of the art round out the stack
&mdash; but each one spends LLM calls, and each one changes what evidence
reaches the verifier. So every one of them ships the same way: behind its
own config flag, default OFF, and judged by the 22F calibration gate. This
phase built all four &mdash; and the gate promptly caught its first real
regression, which is the whole point of having it.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### 22B &mdash; Contextual chunk enrichment (`verify/enrich.py`, `RECEIPTS_ENRICH=1`)

A bare chunk like `def connect()` is ambiguous at query time. With
enrichment on, ingest makes one LLM call per artifact to generate a
one-line context ("connection factory for the postgres pool in
backend/db") and prepends it to the chunk before embedding — Anthropic's
contextual-retrieval technique. Both the embedding AND the BM25 index see
the context. Context lines are cached by the raw chunk's content hash in
the KB directory, so re-ingesting unchanged code regenerates nothing and
the incremental-sync guarantee survives. A failed generation falls back to
a mechanical line ("function connect in backend/db.py") — enrichment can
never block an ingest.

### 22C &mdash; Corpus-level intelligence (`verify/summaries.py`)

Two layers, split by cost:

- **Zero-LLM, always on**: every ingest now stores a CODE FACTS chunk
  (Phase 12's mined route/model/component/test counts plus git history
  evidence) and an IMPORT MAP chunk (which modules import which) as
  first-class searchable artifacts. A claim like "22 API routes" or
  "modular service layer" can now retrieve *actual corpus-level evidence*
  instead of hoping one code chunk implies it.
- **LLM-powered, `RECEIPTS_SUMMARIES=1`**: RAPTOR-style hierarchical
  summaries — every file gets a 1-2 sentence summary, every top-level
  directory a rollup, and the repo one architecture paragraph — each
  embedded as its own searchable chunk, all cached by input hash.

### 22D &mdash; Query expansion + HyDE (`verify/query_expand.py`, `RECEIPTS_QUERY_EXPANSION=1`)

Claims are recruiter-language; code is code. Expansion rewrites each claim
into 2-3 queries phrased the way the implementing code would look; HyDE
generates a short *hypothetical* snippet that WOULD prove the claim and
searches with that. All result pools merge (dedupe by artifact, keep each
one's best distance). If nothing passes the threshold, ONE
reformulate-and-retry hop fires — bounded by construction, and a test
counts the LLM calls to prove no loop is possible.

### 22E &mdash; LLM-as-reranker (`verify/rerank.py`, `RECEIPTS_RERANK=1`)

Over-fetch ~20 candidates, show the model the claim plus a numbered list,
keep the ones it ranks relevant. The reranker can only REORDER and DROP —
invalid indices are discarded, parse failures keep the original order, and
every survivor still carries its true distance for the threshold gate.

### The gate's first catch (22F, measured on the real 845-artifact KB)

| Configuration | recall@5 | false-evidence chunks |
|---|---|---|
| 22A hybrid (baseline) | 10/10 | 15 |
| + 22D expansion/HyDE | 10/10 | **30** |
| + 22D + 22E rerank | 10/10 | **30** |

Recall was already at ceiling, and expansion **doubled** the false
evidence for fabricated claims. The mechanism is instructive: ask HyDE for
evidence of a "Redis caching layer" in a repo with no Redis, and it
happily writes hypothetical Redis code — which then retrieves the closest
lookalike chunks, some under the threshold. Query expansion makes
*fabricated claims better at fishing*. The LLM verifier downstream would
still likely reject that evidence on reading it, but by the gate's
conservative rule — false evidence must not rise — **22D and 22E stay
default-off**. They exist, they're toggleable, they're tested; they have
not earned the default, and the numbers say so.

That asymmetry is the phase's real lesson: 22A (lexical matching) improved
recall while *reducing* credulity because BM25 only matches text that
actually exists; 22D generates text that doesn't exist and searches with
it, which cuts both ways.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

Without the gate, "more retrieval tech = better" intuition would have
shipped expansion as a default — and every fabricated resume claim would
fish twice as much lookalike evidence into the verifier's context,
pressuring it toward false "Verified" verdicts on exactly the claims the
tool exists to catch. Without the caches, enrichment and summaries would
re-spend their entire LLM budget on every re-ingest, killing the 18B
seconds-not-minutes guarantee. And without corpus-level chunks,
whole-repo claims would stay structurally unverifiable no matter how good
chunk retrieval got.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **Contextual retrieval** | Prepending a generated one-line description to a chunk before indexing, so search sees what the chunk is *for*, not just its raw text. |
| **RAPTOR** | A technique that builds a tree of summaries over a corpus (file → directory → repo here) and indexes the summaries alongside the chunks, so questions at any altitude find evidence at that altitude. |
| **HyDE** | Hypothetical Document Embeddings: generate a fake document that would answer the query, then search with the fake — fake-to-real similarity often beats question-to-real. Powerful, and — as measured — dangerous for a verification tool. |
| **Bounded retry** | A retry that is structurally limited to one attempt (checked by counting LLM calls in a test), as opposed to an agent loop that retries until satisfied. |

</details>

---

## Phase 23 &mdash; PDF Resume Input (The Friction Killer)

<details open>
<summary><strong>What problem does this solve?</strong></summary>

The tool demanded a `.tex` resume &mdash; and most people's resume is a
PDF. Requiring LaTeX source filtered out the overwhelming majority of
potential users at the front door, before they ever saw a verdict. This
phase lets `verify`, `ama`, `dossier`, and `score` accept a `.pdf` (or
`.txt`) directly. And despite the "multimodal" sound of it, it costs
**zero LLM calls and zero API money**: reading text out of a PDF is plain
Python (`pypdf`), and rebuilding the structure is rules, not AI.

</details>

<details open>
<summary><strong>How does it work?</strong></summary>

### One loader, two parsers (`resume/loader.py`)

Every command now loads resumes through a single dispatcher: `.tex` goes
to the macro-aware parser (exact structure &mdash; still the best input),
`.pdf`/`.txt` go to the new heuristic parser. Both emit the identical
`ParsedResume` structures, so claim extraction, verification, AMA, and the
dossier didn't change by a single line. The one deliberate exception:
`rewrite` produces an optimized `.tex` file, which is impossible without
the `.tex` source &mdash; it now says so plainly instead of failing weirdly.

### Rebuilding structure from flat text (`resume/pdf_parser.py`)

A PDF has no `\resumeItem{}` macros to anchor on &mdash; just lines. The
parser rebuilds the tree with layout heuristics, each one earned from a
real failure during development:

- **Sections**: short lines matching a keyword set (Education, Projects,
  Skills&hellip;), singular/plural tolerant &mdash; the real resume's
  "Publication" section was missed until the plural rule was added.
- **Bullets**: lines starting with a bullet glyph &mdash; where "glyph" is
  deliberately loose, because PDF extractors map list markers to arbitrary
  characters (the probe produced `\x7f`, not `•`).
- **Wrapped lines**: a long bullet that continues on the next line gets
  rejoined; a date-only line ("May 2024 &ndash; Aug 2024") merges into the
  heading above it rather than becoming a phantom entry.
- **Skills-style sections**: every line ("Languages: Python, SQL") becomes
  its own claim-bearing entry, matching the .tex parser's behavior.

### Honesty at the boundary

A scanned/image PDF has no text layer at all. The parser refuses it with
"export a text-based PDF or use the .tex source" &mdash; it never OCR-guesses.
Same rule as everywhere else in this project: a wrong parse would produce
wrong verdicts wearing a confident face.

### Measured against ground truth

The acid test: compile the real resume's `.tex` to PDF with pdflatex, parse
the PDF, and compare against parsing the `.tex` directly. Result: name
correct, **all 6 sections found, 101 vs 109 claims extracted, 85% exact
claim-value overlap** &mdash; the missing slice is whitespace variants from
PDF text extraction ("10 000-row" versus "10000-row"), not lost content.
Good enough to verify a resume you never wrote LaTeX for.

</details>

<details open>
<summary><strong>What would happen if this didn't exist?</strong></summary>

The install funnel would leak at its widest point: "point it at your
resume" would carry a silent asterisk &mdash; *only if your resume is LaTeX
source* &mdash; and most users would bounce at the very first command. For
a tool whose pitch is reducing interview-prep friction, demanding a niche
typesetting format was the biggest friction in the product.

</details>

<details>
<summary><strong>New terms</strong></summary>

| Term | Definition |
|------|-----------|
| **Text layer** | The machine-readable text embedded in a normal PDF. Exported PDFs have one; scanned photographs of paper don't &mdash; which is why the former parse and the latter are refused. |
| **Layout heuristics** | Rules that infer document structure from visual conventions (short caps line = section header, glyph-prefixed line = bullet) instead of explicit markup. |
| **Dispatcher** | One function that picks the right parser by file extension, so every command supports every format through a single door. |

</details>

---

<br>

<p align="center">
  <sub>
    You just read the entire system, phase by phase.<br>
    Every design decision. Every trade-off. Every "why."<br>
    Now go explain it like you built it &mdash; because you understand it.
  </sub>
</p>
