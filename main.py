import argparse
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from src.agent import run_agent
from src.llm import GeminiClient
from src.search import TavilySearch

DEFAULT_DOMAINS = ["postman.com", "supabase.com", "vapi.ai"]
OUTPUT_DIR = Path(__file__).parent / "sample_output"
LOGGER = logging.getLogger("main")


def setup_logging():
    OUTPUT_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[logging.StreamHandler(),
                  logging.FileHandler(OUTPUT_DIR / "run.log", encoding="utf-8")],
    )


def process(domain: str, llm, search, args) -> dict:
    """Never raises: one bad site must not stop the others."""
    llm.reset_usage()
    search.searches = 0
    try:
        result = run_agent(domain, llm, search, args.max_pages, args.timeout)
    except Exception as exc:
        LOGGER.exception("Failed on %s", domain)
        result = {"status": "failed", "error": f"{type(exc).__name__}: {exc}"[:300],
                  "company_intelligence": None, "pages": [], "crawl_errors": []}
    usage = {**llm.usage_report(), "search_requests": search.searches}
    LOGGER.info("%s: %s | pages=%s | tokens=%s | est. cost=$%s | searches=%s",
                domain, result["status"], len(result["pages"]), usage["total_tokens"],
                usage["estimated_cost_usd"], usage["search_requests"])
    return {"domain": domain, **result, "usage": usage}


def save(results: list):
    payload = {"generated_at_utc": datetime.now(timezone.utc).isoformat(), "results": results}
    (OUTPUT_DIR / "enrichment_results.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    rows = []
    for item in results:
        info = item["company_intelligence"] or {}
        leaders = [f"{p['name']} ({p['role'] or 'role unknown'}) {p['linkedin_url'] or ''}".strip()
                   for p in info.get("leadership_team", [])]
        rows.append({
            "domain": item["domain"],
            "status": item["status"],
            "company_name": info.get("company_name"),
            "company_overview": info.get("company_overview"),
            "target_audience_icp": info.get("target_audience_icp"),
            "contact_emails": "; ".join(info.get("public_contact_emails", [])),
            "leadership": "; ".join(leaders),
            "confidence": info.get("data_confidence_score"),
            "pages_read": len(item["pages"]),
            "total_tokens": item["usage"]["total_tokens"],
            "estimated_cost_usd": item["usage"]["estimated_cost_usd"],
            "error": item["error"],
        })
    pd.DataFrame(rows).to_csv(OUTPUT_DIR / "enrichment_summary.csv", index=False)


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="Autonomous Lead Enrichment Agent")
    parser.add_argument("domains", nargs="*", help="company domains (default: the 3 test targets)")
    parser.add_argument("--max-pages", type=int, default=int(os.getenv("MAX_PAGES", "6")))
    parser.add_argument("--timeout", type=int, default=int(os.getenv("PAGE_TIMEOUT_MS", "25000")),
                        help="per page, in milliseconds")
    args = parser.parse_args()

    setup_logging()
    try:
        llm = GeminiClient()
    except RuntimeError as exc:
        raise SystemExit(str(exc))
    search = TavilySearch()
    if not search.enabled:
        LOGGER.warning("TAVILY_API_KEY not set: LinkedIn/founder search is off.")

    results = []
    for domain in args.domains or DEFAULT_DOMAINS:
        results.append(process(domain, llm, search, args))
        save(results)  # save as we go, so a Ctrl+C keeps finished companies

    ok = sum(r["status"] == "success" for r in results)
    print(f"\nDone: {ok}/{len(results)} succeeded. See the {OUTPUT_DIR}/ folder.")


if __name__ == "__main__":
    main()
