"""Offline tests: a tiny local website plus a fake LLM and fake search."""
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.agent import run_agent  # noqa: E402
from src.models import Extraction, LeaderList, PagePlan, TeamMember  # noqa: E402

FOOTER = '<footer><a href="mailto:sales@acme.test?subject=hi">Email us</a></footer>'
SITE = {
    "/": f"""<title>Acme</title><main><h1>Acme builds APIs</h1>
        <p>Acme is a platform for developers who build backend applications every day.</p>
        <a href="/about">About</a> <a href="/gone">Team</a></main>{FOOTER}""",
    # content added by JavaScript: only visible to a real browser
    "/about": """<title>About Acme</title><main id="m"></main><script>
        document.getElementById('m').innerHTML =
          '<h2>Our founders</h2><p>Jane Doe, CEO <a href="https://www.linkedin.com/in/janedoe/">in</a></p>' +
          '<p>Ravi Kumar, CTO. We started Acme to make backend work simple.</p>';
        </script>""",
    "/blocked": "<title>Just a moment...</title><p>Verify you are human</p>",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        root = "/blocked" if self.server.block_all else self.path
        body = SITE.get(root)
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write((body or "not found").encode())

    def log_message(self, *args):
        pass


def serve(block_all=False):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.block_all = block_all
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


class FakeLLM:
    def __init__(self, fail=False):
        self.fail = fail

    def generate(self, prompt, schema):
        if schema is PagePlan:
            return PagePlan(urls=["https://evil.example/not-on-the-list"])
        if self.fail:
            raise RuntimeError("LLM down")
        if schema is LeaderList:
            return LeaderList(people=[])
        return Extraction(
            company_name="Acme",
            company_overview="Acme builds an API platform. It helps developers ship backends faster.",
            target_audience_icp="Backend developers",
            leadership_team=[
                TeamMember(name="Jane Doe", role="CEO", linkedin_url="https://www.linkedin.com/in/janedoe"),
                TeamMember(name="Ravi Kumar", role="CTO", linkedin_url="https://www.linkedin.com/in/made-up"),
                TeamMember(name="Invented Person", role="COO"),
            ],
        )


class FakeSearch:
    enabled = True

    def search(self, query):
        return [{"title": "Ravi Kumar - CTO - Acme | LinkedIn",
                 "url": "https://in.linkedin.com/in/ravik", "content": "CTO at Acme"}]


class PipelineTest(unittest.TestCase):
    def run_site(self, block_all=False, fail=False):
        server, url = serve(block_all)
        try:
            return run_agent(url, FakeLLM(fail), FakeSearch(), max_pages=4, timeout_ms=10000)
        finally:
            server.shutdown()
            server.server_close()

    def test_full_run(self):
        result = self.run_site()
        info = result["company_intelligence"]
        people = {p["name"]: p["linkedin_url"] for p in info["leadership_team"]}
        self.assertEqual(result["status"], "success")
        self.assertEqual(info["public_contact_emails"], ["sales@acme.test"])
        self.assertEqual(people, {"Jane Doe": "https://www.linkedin.com/in/janedoe",
                                  "Ravi Kumar": "https://in.linkedin.com/in/ravik"})
        self.assertIn("HTTP 404", [e["error"] for e in result["crawl_errors"]])

    def test_bot_wall(self):
        result = self.run_site(block_all=True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("bot protection", result["error"])

    def test_llm_failure_keeps_emails(self):
        result = self.run_site(fail=True)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["company_intelligence"]["public_contact_emails"], ["sales@acme.test"])

    def test_dead_domain(self):
        result = run_agent("http://127.0.0.1:1", FakeLLM(), FakeSearch(), timeout_ms=5000)
        self.assertEqual(result["status"], "failed")


if __name__ == "__main__":
    unittest.main()
