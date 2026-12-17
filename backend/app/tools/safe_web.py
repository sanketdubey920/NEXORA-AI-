"""SSRF-protected web search and page retrieval tools for Company Research."""

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

from app.core.config import get_settings

MAX_REDIRECTS = 3
DEFAULT_TIMEOUT_S = 8.0
DEFAULT_MAX_BYTES = 200_000


class SSRFBlockedError(ValueError):
    """Raised when a URL targets a disallowed scheme, host, or private/internal IP."""


@dataclass(frozen=True)
class FetchedSource:
    """Sanitized external webpage content with retrieval timestamp."""

    url: str
    title: str
    text_excerpt: str
    retrieved_at: str


@dataclass(frozen=True)
class SearchResultItem:
    """Verified search result metadata."""

    title: str
    url: str
    snippet: str
    published_date: str | None = None
    retrieved_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg"}:
            self._skip = True
        elif t == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript", "svg"}:
            self._skip = False
        elif t == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        cleaned = " ".join(data.split())
        if not cleaned:
            return
        if self._in_title:
            self.title_parts.append(cleaned)
        else:
            self.text_parts.append(cleaned)


def _is_disallowed_ip(ip_str: str) -> bool:
    addr = ipaddress.ip_address(ip_str)
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_public_https_url(url: str) -> str:
    """Enforce HTTPS-only public URLs and block localhost/private/link-local IPs."""
    raw = url.strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "https":
        raise SSRFBlockedError("Only HTTPS URLs are permitted for external research.")
    if not parsed.hostname:
        raise SSRFBlockedError("URL must include a valid hostname.")

    host = parsed.hostname.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise SSRFBlockedError("Localhost and .local hostnames are blocked.")

    # Direct IP literal check
    try:
        if _is_disallowed_ip(host):
            raise SSRFBlockedError("Private or internal IP addresses are blocked.")
        return raw
    except ValueError:
        pass

    # DNS resolution check
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFBlockedError(f"Could not resolve hostname: {host}") from exc

    if not infos:
        raise SSRFBlockedError(f"No DNS records resolved for: {host}")

    for info in infos:
        ip_str = str(info[4][0])
        if _is_disallowed_ip(ip_str):
            raise SSRFBlockedError(f"Resolved IP {ip_str} is in a blocked private/internal range.")

    return raw


def safe_fetch_page_text(
    url: str,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> FetchedSource:
    """Fetch a public HTTPS page safely with redirect validation, timeout, and size cap."""
    current_url = validate_public_https_url(url)

    with httpx.Client(timeout=timeout_s, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            validate_public_https_url(current_url)
            headers = {"User-Agent": "NexoraAICareerBot/1.0"}
            with client.stream("GET", current_url, headers=headers) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    loc = resp.headers.get("location")
                    if not loc:
                        raise SSRFBlockedError("Redirect missing Location header.")
                    current_url = urljoin(current_url, loc)
                    continue
                resp.raise_for_status()

                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        chunks.append(chunk[: max_bytes - (total - len(chunk))])
                        break
                    chunks.append(chunk)
                raw_html = b"".join(chunks).decode("utf-8", errors="replace")
                break
        else:
            raise SSRFBlockedError("Exceeded maximum safe redirect hops.")

    parser = _TextExtractor()
    parser.feed(raw_html)
    title = " ".join(parser.title_parts).strip() or current_url
    text = re.sub(r"\s+", " ", " ".join(parser.text_parts)).strip()[:8000]
    return FetchedSource(
        url=current_url,
        title=title[:200],
        text_excerpt=text,
        retrieved_at=datetime.now(UTC).isoformat(),
    )


def search_company_sources(company_name: str, role_title: str) -> list[SearchResultItem]:
    """Search reputable public sources via Tavily if configured; validate all URLs."""
    cfg = get_settings()
    if not cfg.tavily_api_key:
        return []

    query = f"{company_name} engineering technology stack products {role_title}".strip()
    try:
        with httpx.Client(timeout=DEFAULT_TIMEOUT_S) as client:
            resp = client.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": cfg.tavily_api_key,
                    "query": query,
                    "search_depth": "basic",
                    "max_results": 5,
                },
            )
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, ValueError):
        return []

    if not isinstance(data, dict):
        return []

    results: list[SearchResultItem] = []
    for item in data.get("results", []):
        if not isinstance(item, dict):
            continue
        raw_url = str(item.get("url", ""))
        try:
            safe_url = validate_public_https_url(raw_url)
        except SSRFBlockedError:
            continue
        results.append(
            SearchResultItem(
                title=str(item.get("title", safe_url))[:200],
                url=safe_url,
                snippet=str(item.get("content", ""))[:1200],
                published_date=item.get("published_date"),
            )
        )
    return results


def search_public_web(
    query: str, company_name: str = "", role_title: str = ""
) -> list[SearchResultItem]:
    """Search public web sources: uses Tavily when configured, else Wikipedia & DuckDuckGo APIs."""
    if company_name:
        tavily_hits = search_company_sources(company_name, role_title)
        if tavily_hits:
            return tavily_hits

    results: list[SearchResultItem] = []
    clean_query = (company_name or query).strip()[:200]
    if not clean_query:
        return results

    headers = {"User-Agent": "NexoraAICareerAgent/1.0 (+https://localhost)"}
    try:
        with httpx.Client(timeout=DEFAULT_TIMEOUT_S, headers=headers) as client:
            # 1. Wikipedia OpenSearch public API
            wiki_resp = client.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "opensearch",
                    "search": clean_query,
                    "limit": 3,
                    "namespace": 0,
                    "format": "json",
                },
            )
            if wiki_resp.status_code == 200:
                wiki_data = wiki_resp.json()
                if isinstance(wiki_data, list) and len(wiki_data) >= 4:
                    titles, descs, urls = wiki_data[1], wiki_data[2], wiki_data[3]
                    for title, desc, raw_url in zip(titles, descs, urls, strict=False):
                        try:
                            safe_url = validate_public_https_url(str(raw_url))
                        except SSRFBlockedError:
                            continue
                        results.append(
                            SearchResultItem(
                                title=str(title)[:200],
                                url=safe_url,
                                snippet=str(desc)[:1200] or f"Public reference for {title}",
                                published_date=None,
                            )
                        )

            # 2. DuckDuckGo Instant Answer public API
            ddg_resp = client.get(
                "https://api.duckduckgo.com/",
                params={"q": clean_query, "format": "json", "no_html": 1, "skip_disambig": 1},
            )
            if ddg_resp.status_code == 200:
                ddg = ddg_resp.json()
                if isinstance(ddg, dict) and ddg.get("AbstractURL") and ddg.get("AbstractText"):
                    try:
                        safe_url = validate_public_https_url(str(ddg["AbstractURL"]))
                        results.append(
                            SearchResultItem(
                                title=str(ddg.get("Heading") or clean_query)[:200],
                                url=safe_url,
                                snippet=str(ddg["AbstractText"])[:1200],
                                published_date=None,
                            )
                        )
                    except SSRFBlockedError:
                        pass
    except (httpx.HTTPError, ValueError):
        return results

    # Deduplicate by URL
    seen: set[str] = set()
    unique: list[SearchResultItem] = []
    for item in results:
        if item.url not in seen:
            seen.add(item.url)
            unique.append(item)
    return unique[:5]
