"""Web search (Tavily) used only to fill gaps about leadership."""
import logging
import os
import re

import requests

LOGGER = logging.getLogger(__name__)


class TavilySearch:
    def __init__(self):
        self.api_key = os.getenv("TAVILY_API_KEY")
        self.searches = 0

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def search(self, query: str) -> list[dict]:
        """Return [{title, url, content}]. A failed search returns [] and never raises."""
        if not self.enabled:
            return []
        try:
            response = requests.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"query": query, "max_results": 5, "search_depth": "basic"},
                timeout=20,
            )
            response.raise_for_status()
            self.searches += 1
            return response.json().get("results", [])
        except (requests.RequestException, ValueError) as exc:
            LOGGER.warning("Search failed for %r: %s", query, exc)
            return []


def words(text: str) -> set:
    return set(re.findall(r"\w+", text.lower()))


def pick_linkedin_profile(results: list[dict], person: str, company: str) -> str | None:
    """Accept a profile only if the name is in the title AND the company is mentioned.

    Strict on purpose: a missing link is better than the wrong person.
    """
    for r in results:
        url = r.get("url", "").split("?")[0].rstrip("/")
        if "linkedin.com/in/" not in url:
            continue
        title = words(r.get("title", ""))
        everything = title | words(r.get("content", ""))
        if words(person) <= title and words(company) <= everything:
            return url
    return None
