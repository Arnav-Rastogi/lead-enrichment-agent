# Autonomous Lead Enrichment Agent

Give it company domains, get back structured company intelligence: overview, target
audience, contact emails, leadership (with LinkedIn) and a confidence score.

## How it works

```
homepage -> LLM picks pages -> read pages -> LLM extracts -> search for missing people -> JSON/CSV
```

| File | What it does |
|---|---|
| `src/agent.py` | the multi-step loop and the checks on LLM output |
| `src/crawler.py` | Playwright fetching and HTML cleaning |
| `src/llm.py` | Gemini structured output, retries, token and cost tracking |
| `src/search.py` | Tavily search for founders / LinkedIn |
| `src/models.py` | Pydantic schemas |

## Setup

Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
cp .env.example .env             # then add your keys
python main.py                   # runs postman.com, supabase.com, vapi.ai
python main.py stripe.com        # or any other domains
```

Results go to `outputs/` (`enrichment_results.json`, `enrichment_summary.csv`, `run.log`).

Tests (no API keys needed, uses a small local website):

```bash
python -m unittest discover tests
```

## Design choices

- **Emails are read by code, not by the LLM.** They are taken from `mailto:` links and page
  text before the footer is removed, so the model cannot invent one.
- **LLM output is checked.** A person is kept only if the name appears in the source text,
  and a LinkedIn URL only if it was really seen on a page or in a search result.
- **Token saving.** Scripts, styles, SVGs, nav and footers are removed, and each page gets a
  fair share of a 40k character budget.
- **Confidence score is computed** from which fields were filled, so it is reproducible.
  It measures completeness, not correctness.
- **Small custom agent loop** instead of LangGraph: there are only a few steps, and plain
  Python is easier to debug.

## Limitations

- Strict LinkedIn matching misses some real profiles (nicknames, renamed companies).
- Search results can be outdated, so entries from search are flagged in `limitations`.
- It does not solve CAPTCHAs or get around bot protection; blocked sites are reported.
- It does not check robots.txt yet, and processes domains one at a time.
