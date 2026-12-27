"""Thin Gemini wrapper: structured output, retries and token/cost tracking."""
import logging
import os
import time

from google import genai
from google.genai import errors, types

LOGGER = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
# USD per 1M tokens (input, output), checked December 2026.
# Override with GEMINI_INPUT_USD_PER_1M / GEMINI_OUTPUT_USD_PER_1M.
PRICES = {"gemini-3.5-flash-lite": (0.30, 2.50)}


class GeminiClient:
    def __init__(self):
        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is missing. Add it to your .env file.")
        self.client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=60_000))
        self.model = os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self.reset_usage()

    def reset_usage(self):
        self.calls = self.prompt_tokens = self.output_tokens = 0

    def generate(self, prompt: str, schema, retries: int = 3):
        """Return an instance of `schema`. Retries rate limits, server errors and bad JSON."""
        for attempt in range(1, retries + 1):
            try:
                response = self.client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema,
                    ),
                )
                self._count(response)
                return schema.model_validate_json(response.text or "")
            except errors.APIError as exc:
                # 429 = rate limit, 5xx = their side. Anything else won't fix itself.
                if exc.code not in (429, 500, 502, 503, 504) or attempt == retries:
                    raise
                wait = 10 * attempt
            except ValueError:  # pydantic ValidationError is a ValueError
                if attempt == retries:
                    raise
                wait = 1
            LOGGER.warning("LLM call failed (try %s/%s), retrying in %ss", attempt, retries, wait)
            time.sleep(wait)

    def _count(self, response):
        usage = response.usage_metadata
        self.calls += 1
        if not usage:
            return
        self.prompt_tokens += usage.prompt_token_count or 0
        # "thinking" tokens are billed as output, so count them too
        self.output_tokens += (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)

    def usage_report(self) -> dict:
        default_in, default_out = PRICES.get(self.model, (None, None))
        rate_in = float(os.getenv("GEMINI_INPUT_USD_PER_1M") or default_in or 0)
        rate_out = float(os.getenv("GEMINI_OUTPUT_USD_PER_1M") or default_out or 0)
        cost = None
        if rate_in or rate_out:
            cost = round((self.prompt_tokens * rate_in + self.output_tokens * rate_out) / 1e6, 6)
        return {
            "model": self.model,
            "llm_calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.prompt_tokens + self.output_tokens,
            "estimated_cost_usd": cost,
        }
