"""Fetch pages with Playwright and turn the HTML into small, clean text."""
import logging
import re
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

LOGGER = logging.getLogger(__name__)

# keyword in the URL or link text -> how useful the page usually is
KEYWORDS = {
    "about": 10, "team": 10, "leadership": 10, "founder": 9, "company": 9,
    "contact": 8, "people": 7, "pricing": 6, "customers": 4, "product": 3,
    "careers": 2,
}
# tried even if the homepage does not link to them
COMMON_PATHS = ["/about", "/company", "/team", "/contact", "/pricing"]
SKIP_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".pdf", ".zip",
                   ".css", ".js", ".ico", ".mp4", ".xml")
BLOCK_PHRASES = ("just a moment", "verify you are human", "access denied",
                 "attention required", "are you a robot")

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def normalize_domain(domain: str) -> str:
    value = domain.strip()
    if not value:
        raise ValueError("Empty domain")
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    parsed = urlparse(value)
    if not parsed.hostname:
        raise ValueError(f"Invalid domain: {domain}")
    return f"{parsed.scheme}://{parsed.netloc}"


def root_host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def same_site(url: str, host: str) -> bool:
    other = root_host(url)
    return other == host or other.endswith("." + host)


def decode_cloudflare_email(encoded: str) -> str:
    """Cloudflare hides emails as hex; the first byte is the XOR key."""
    try:
        data = bytes.fromhex(encoded)
        return bytes(b ^ data[0] for b in data[1:]).decode()
    except (ValueError, IndexError):
        return ""


def find_contacts(soup: BeautifulSoup) -> tuple[set, set, set]:
    """Return (mailto emails, emails in visible text, LinkedIn URLs).

    Runs on the full page, because these usually sit in the footer
    that we strip out later.
    """
    mailto, linkedin = set(), set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            address = href[7:].split("?")[0].strip().lower()
            if EMAIL_RE.fullmatch(address):
                mailto.add(address)
        elif "linkedin.com/" in href.lower():
            linkedin.add(href.split("?")[0].rstrip("/"))

    for node in soup.select("[data-cfemail]"):
        address = decode_cloudflare_email(node["data-cfemail"]).lower()
        if EMAIL_RE.fullmatch(address):
            mailto.add(address)

    visible = BeautifulSoup(str(soup), "html.parser")
    for node in visible(["script", "style", "noscript", "svg"]):
        node.decompose()
    in_text = {e.lower().rstrip(".") for e in EMAIL_RE.findall(visible.get_text(" "))}
    return mailto, in_text, linkedin


def extract_links(soup: BeautifulSoup, page_url: str, host: str) -> dict:
    """Same-site links as {url: link text}."""
    links = {}
    for a in soup.find_all("a", href=True):
        url, _ = urldefrag(urljoin(page_url, a["href"].strip()))
        url = url.rstrip("/")
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not same_site(url, host):
            continue
        if parsed.path.lower().endswith(SKIP_EXTENSIONS):
            continue
        if not links.get(url):
            links[url] = a.get_text(" ", strip=True)[:60]
    return links


def score_link(url: str, text: str) -> int:
    path = urlparse(url).path.lower()
    haystack = f"{path} {text.lower()}"
    score = max((pts for word, pts in KEYWORDS.items() if word in haystack), default=0)
    # prefer /about over /blog/2021/something-about-x
    return score - 2 * max(path.count("/") - 1, 0)


def clean_text(soup: BeautifulSoup, max_chars: int) -> str:
    """Strip boilerplate and return markdown-like text. Modifies the soup."""
    for node in soup(["script", "style", "noscript", "svg", "iframe", "canvas",
                      "nav", "footer", "form"]):
        node.decompose()
    for node in soup.select("[aria-hidden='true'], [class*='cookie'], [id*='cookie']"):
        # never drop the whole page just because <body> has a cookie class
        if node.decomposed or node.name in ("html", "body", "main"):
            continue
        if len(node.get_text()) < 1500:
            node.decompose()

    # keep LinkedIn URLs next to the person they belong to
    for a in soup.find_all("a", href=True):
        if "linkedin.com/in/" in a["href"]:
            url = a["href"].split("?")[0].rstrip("/")
            a.string = f"{a.get_text(' ', strip=True)} (LinkedIn: {url})"

    for h in soup.find_all(["h1", "h2", "h3"]):
        h.string = f"## {h.get_text(' ', strip=True)}"

    main = soup.find("main") or soup.body or soup
    lines, seen = [], set()
    for line in main.get_text("\n", strip=True).splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        # repeated long lines are usually carousels or duplicated menus
        if len(line) < 2 or (len(line) > 40 and line in seen):
            continue
        seen.add(line)
        lines.append(line)
    return "\n".join(lines)[:max_chars]


def parse_page(html: str, url: str, host: str, max_chars: int = 9000) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    mailto, in_text, linkedin = find_contacts(soup)
    links = extract_links(soup, url, host)
    return {
        "url": url,
        "title": title,
        "links": links,
        "mailto_emails": mailto,
        "text_emails": in_text,
        "linkedin_urls": linkedin,
        "text": clean_text(soup, max_chars),
    }


def page_problem(title: str, text: str) -> str | None:
    """Spot bot walls and 'soft' 404 pages that return HTTP 200."""
    title = title.lower()
    short = len(text) < 600
    if short and any(p in f"{title} {text.lower()}" for p in BLOCK_PHRASES):
        return "Blocked by bot protection"
    if "page not found" in title or title.startswith("404"):
        return "Page not found (soft 404)"
    if len(text) < 50:
        return "No readable content"
    return None


def fetch_page(page, url: str, timeout_ms: int, max_chars: int) -> tuple[dict | None, str | None]:
    """Open one URL. Returns (page_data, None) or (None, error message)."""
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        if response and response.status >= 400:
            return None, f"HTTP {response.status}"
        try:
            page.wait_for_load_state("networkidle", timeout=min(timeout_ms, 6000))
        except PlaywrightTimeoutError:
            pass  # sites with analytics never go fully idle
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")  # lazy sections
        page.wait_for_timeout(500)

        data = parse_page(page.content(), page.url.rstrip("/"), root_host(page.url), max_chars)
        problem = page_problem(data["title"], data["text"])
        return (None, problem) if problem else (data, None)
    except PlaywrightTimeoutError:
        return None, "Timed out"
    except Exception as exc:
        return None, str(exc).splitlines()[0][:200]
