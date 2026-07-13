<h1 align="center">SETUP DOSSIER</h1>

<p align="center">
  <strong>From zero to verified in under five minutes.</strong><br>
  <sub>No paid keys. No cloud accounts. Just your machine and your code.</sub>
</p>

<br>

---

## Route A &mdash; Install from PyPI

For people who just want the tool:

```bash
pip install codebase-receipts-cli
```

This puts `receipts` on your PATH. Then run the guided setup — it asks
which provider you want, where to get a key, stores everything in
`~/.receipts/.env` (works from any folder), and validates the connection:

```bash
receipts setup
receipts check      # confirm: shows provider + resolved models
```

Optional extras:

```bash
pip install codebase-receipts-cli[pdf]        # PDF export for dossiers (.md → .pdf, pure Python)
pip install codebase-receipts-cli[anthropic]  # Claude as the chat provider
pip install codebase-receipts-cli[openai]     # OpenAI / Groq / OpenRouter
```

Config resolution order (first hit wins): real environment variables →
`.env` in the current folder → `~/.receipts/.env` from `receipts setup`.

If you'd rather not use the wizard, skip to
[**Step 3**](#3--ollama-the-free-local-engine) and write the `.env` by hand.

## Route B &mdash; Install from Source

For people who want to hack on it.

### 1 &mdash; Get `uv` (the package manager)

This project uses [uv](https://docs.astral.sh/uv/) instead of pip.

<table>
<tr><td><strong>Windows (PowerShell)</strong></td></tr>
<tr><td>

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

</td></tr>
<tr><td><strong>macOS / Linux</strong></td></tr>
<tr><td>

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

</td></tr>
</table>

Verify: `uv --version`

### 2 &mdash; Install Dependencies

From the project root (the folder with `pyproject.toml`):

```bash
uv sync --group dev
```

This creates `.venv/` and installs everything — runtime deps, test tools
(pytest, ruff, black), and pre-commit hooks. You never activate the venv;
prefix commands with `uv run` instead.

Optional &mdash; install git hooks for auto-formatting on commit:

```bash
uv run pre-commit install
```

---

<h3 id="3--ollama-the-free-local-engine">3 &mdash; Ollama (the free, local engine)</h3>

Receipts defaults to Ollama. Your code and resume never leave your machine.

| Step | Command / Action |
|------|-----------------|
| Install | Download from [ollama.com/download](https://ollama.com/download) |
| Start | Launch the Ollama app (Win/Mac) or `ollama serve` (Linux) |
| Pull chat model | `ollama pull gpt-oss:20b` |
| Pull embed model | `ollama pull nomic-embed-text` |

> [!TIP]
> `gpt-oss:20b` needs ~16 GB RAM. If that's too much, use a lighter model:
> ```bash
> ollama pull gemma3:4b
> ```
> Then set `OLLAMA_CHAT_MODEL=gemma3:4b` in your `.env`.

Check what you have: `ollama list`

### 4 &mdash; Gemini API Key (optional, free)

Only needed if you want to use Google Gemini instead of Ollama.

1. Go to [aistudio.google.com/apikey](https://aistudio.google.com/apikey)
2. Sign in &rarr; **Create API key** &rarr; copy it
3. Paste it into `GEMINI_API_KEY` in your `.env` (next step)

The key is free. No billing setup. Free-tier rate limits apply (~10 req/min).

### 5 &mdash; Create Your `.env`

```bash
cp .env.example .env
```

<table>
<tr><th>Variable</th><th>What it does</th></tr>
<tr><td><code>RECEIPTS_PROVIDER</code></td><td>Which LLM backend: <code>ollama</code> (default), <code>gemini</code>, <code>anthropic</code>, <code>openai</code>, or <code>fake</code></td></tr>
<tr><td><code>OLLAMA_HOST</code></td><td>Where Ollama listens. Default <code>http://localhost:11434</code> &mdash; rarely needs changing</td></tr>
<tr><td><code>OLLAMA_CHAT_MODEL</code></td><td>Model for code reasoning &amp; verification</td></tr>
<tr><td><code>OLLAMA_EMBED_MODEL</code></td><td>Model for indexing code. Don't switch after ingesting (vectors aren't compatible)</td></tr>
<tr><td><code>GEMINI_API_KEY</code></td><td>Free Google AI Studio key. Leave empty if using Ollama</td></tr>
<tr><td><code>GEMINI_CHAT_MODEL</code></td><td>Gemini chat model (free-tier eligible)</td></tr>
<tr><td><code>GEMINI_EMBED_MODEL</code></td><td>Gemini embedding model. Same warning: don't switch mid-project</td></tr>
<tr><td><code>ANTHROPIC_API_KEY</code></td><td>Paid. Only if <code>RECEIPTS_PROVIDER=anthropic</code></td></tr>
<tr><td><code>OPENAI_API_KEY</code></td><td>Paid. Only if <code>RECEIPTS_PROVIDER=openai</code></td></tr>
</table>

Your `.env` is gitignored. Never commit it. Never share the keys inside it.

---

## 6 &mdash; First Run

### Preflight check

```bash
uv run receipts check
```

```
Configured provider: ollama
OK - provider 'ollama' is ready.
```

### Ingest a codebase

```bash
uv run receipts ingest path/to/some/project
```

A successful run prints: ASCII file tree, secrets report (committed `.env`
files get flagged in red), artifact count, and KB confirmation:

```
Extracted 112 artifact(s), ~21365 tokens (budget 100000).

Embedding 112 artifact(s) via 'ollama' ...
Knowledge base: 112 artifact(s) stored in ~/.receipts/kb/myproject_a1b2c3d4
```

### Verify your resume

```bash
uv run receipts verify resume.tex path/to/some/project
```

Each claim is classified **Verified**, **Plausible**, or **Unsupported**.
Add flags for more:

| Flag | What it adds |
|------|-------------|
| `--rewrite` | Honest rewrites for weak bullets |
| `--jd jd.txt` | Keyword gap analysis against a job description |
| `--threshold 0.4` | Stricter evidence matching (default 0.5, lower = stricter) |

### Launch the TUI

```bash
uv run receipts tui resume.tex path/to/some/project
```

Full-screen terminal dashboard: file tree, claims table (sortable, color-coded),
rewrites diff view, live LLM log, token counter.

| Key | Action |
|-----|--------|
| `c` | Claims tab |
| `r` | Rewrites tab |
| `l` | Log tab |
| `q` | Quit |

### Mock interview

```bash
uv run receipts ama resume.tex path/to/some/project --rounds 5
```

Runs verification, then starts an interactive Q&A loop. Unsupported claims
get asked about 3x more often. Each round:

1. Pointed technical question about a specific claim
2. Your answer
3. Natural follow-up
4. Your follow-up answer
5. Assessment: did it hold up?

Ends with a summary of strengths, weaknesses, and overall readiness.
Type `quit` or `q` at any prompt to end early.

### Token ledger

```bash
uv run receipts ledger
```

Shows lifetime totals across all sessions &mdash; how many LLM calls, tokens
consumed, and estimated cost. Ollama calls are $0 but still logged for
consistency.

### Run the test suite

```bash
uv run pytest
```

136 tests, zero network access, no Ollama needed.

---

## Troubleshooting

<table>
<tr>
<td><strong>"Could not reach Ollama at http://localhost:11434"</strong></td>
<td>Ollama isn't running. Start the app (Win/Mac) or <code>ollama serve</code> (Linux). If it listens elsewhere, set <code>OLLAMA_HOST</code> in <code>.env</code>.</td>
</tr>
<tr>
<td><strong>"No Gemini API key configured"</strong></td>
<td>You set <code>RECEIPTS_PROVIDER=gemini</code> but <code>GEMINI_API_KEY</code> is empty. Get a free key (step 4) or switch back to <code>ollama</code>.</td>
</tr>
<tr>
<td><strong><code>uv: command not found</code></strong></td>
<td>uv isn't installed (step 1). Re-run the install script, then <code>uv sync --group dev</code>.</td>
</tr>
<tr>
<td><strong>"Ollama model '...' is not available locally"</strong></td>
<td>The configured model isn't pulled. Run <code>ollama pull &lt;model&gt;</code> or point the config at something from <code>ollama list</code>.</td>
</tr>
</table>
