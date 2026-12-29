"""Crawl a site, run the page rules and check links between pages."""

from __future__ import annotations

import hashlib
import re
import time
import urllib.robotparser
import xml.etree.ElementTree as ET
from collections import defaultdict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from urllib.parse import unquote, urldefrag, urljoin, urlsplit, urlunsplit

from . import rules as R
from .dom import Document, Element, parse_html
from .fetch import Fetcher
from .models import Issue, Report, Response

# Status codes that external sites return to automated clients regardless of
# whether the page exists (429 Too Many Requests; 999 used by LinkedIn).
UNVERIFIABLE_STATUS = frozenset({429, 999})

SKIP_SCHEMES = ("mailto:", "tel:", "javascript:", "data:", "sms:", "ftp:", "blob:", "about:")


@dataclass
class Options:
    max_pages: int = 200
    external: bool = False
    check_resources: bool = True
    respect_robots: bool = True
    use_sitemap: bool = True
    site_checks: bool = True
    workers: int = 8
    timeout: float = 10.0
    exclude: list[str] = field(default_factory=list)
    local: bool = False  # checking a local directory served on 127.0.0.1


@dataclass
class _Link:
    page: str
    target: str  # absolute URL without fragment
    fragment: str
    raw: str
    element: Element
    kind: str  # "link" or "resource"


def normalize(url: str) -> str:
    """Canonical form used for de-duplication: no fragment, lower-case host,
    default ports removed, empty path replaced by '/'."""
    url, _ = urldefrag(url)
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port  # raises ValueError for an invalid port
    netloc = f"[{host}]" if ":" in host else host
    if parts.username:
        netloc = f"{parts.username}@{netloc}"
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))


def origin(url: str) -> str:
    parts = urlsplit(normalize(url))
    return f"{parts.scheme}://{parts.netloc}"


def safe_join(base: str, url: str) -> str | None:
    """urljoin that returns None for URLs Python cannot parse (bad IPv6
    literal, port out of range) instead of raising."""
    try:
        joined = urljoin(base, url)
        _ = urlsplit(joined).port  # raises ValueError for an invalid port
    except ValueError:
        return None
    return joined


def _base_url(doc: Document, page_url: str) -> str:
    base = doc.find("base")
    if base is not None and base.get("href"):
        return safe_join(page_url, base.attrs["href"].strip()) or page_url
    return page_url


def _is_noindex(directives: str) -> bool:
    words = re.split(r"[\s,:]+", directives.lower())
    return "noindex" in words or "none" in words


class Crawler:
    def __init__(
        self,
        start_url: str,
        options: Options | None = None,
        fetcher: Fetcher | None = None,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        self.start_url = normalize(start_url)
        self.origin = origin(self.start_url)
        self.options = options or Options()
        self.fetcher = fetcher or Fetcher(timeout=self.options.timeout)
        self.progress = progress or (lambda _msg: None)
        self._exclude = [re.compile(p) for p in self.options.exclude]
        self.responses: dict[str, Response] = {}
        self.documents: dict[str, Document] = {}
        self.links: list[_Link] = []
        self.issues: list[Issue] = []
        self.robots: urllib.robotparser.RobotFileParser | None = None
        self._robots_found = False
        self._sitemap_found = False
        self._from_sitemap: set[str] = set()
        self._by_digest: dict[str, str] = {}

    # -- helpers -----------------------------------------------------------

    def is_internal(self, url: str) -> bool:
        try:
            return origin(url) == self.origin
        except ValueError:
            return False

    def is_excluded(self, url: str) -> bool:
        return any(p.search(url) for p in self._exclude)

    def allowed_by_robots(self, url: str) -> bool:
        if not self.options.respect_robots or self.robots is None:
            return True
        return self.robots.can_fetch(self.fetcher.user_agent, url)

    def _fetch_many(self, urls: Iterable[str], check_only: bool = False) -> None:
        todo = [u for u in dict.fromkeys(urls) if u not in self.responses]
        if not todo:
            return
        fn = self.fetcher.check if check_only else self.fetcher.fetch
        with ThreadPoolExecutor(max_workers=max(1, self.options.workers)) as pool:
            for url, resp in zip(todo, pool.map(fn, todo), strict=True):
                self.responses[url] = resp

    # -- site files ----------------------------------------------------------

    def _load_robots(self) -> list[str]:
        """Fetch robots.txt; return sitemap URLs it declares."""
        resp = self.fetcher.fetch(self.origin + "/robots.txt")
        if not (
            resp.ok
            and resp.body
            and normalize(resp.final_url).endswith("/robots.txt")
            and not resp.is_html  # single-page apps answer every path with HTML
        ):
            return []
        self._robots_found = True
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(resp.text().splitlines())
        self.robots = parser
        joined = (safe_join(self.origin + "/", u) for u in parser.site_maps() or [])
        return [u for u in joined if u]

    def _load_sitemaps(self, declared: list[str]) -> list[str]:
        if self.options.local:
            # robots.txt in a build folder names the production URL; use the
            # same path on the local server instead of going to the network.
            declared = [self._to_local(u) for u in declared]
        candidates = declared or [self.origin + "/sitemap.xml"]
        found: list[str] = []
        seen: set[str] = set()
        while candidates and len(seen) < 20:
            url = candidates.pop(0)
            if url in seen:
                continue
            seen.add(url)
            resp = self.fetcher.fetch(url)
            if not (resp.ok and resp.body):
                continue
            try:
                root = ET.fromstring(resp.body)
            except ET.ParseError:
                continue
            self._sitemap_found = True
            # <loc> must be absolute per the sitemap protocol; resolve relative
            # values anyway so that locally built sites can be checked.
            joined = (
                safe_join(url, el.text.strip())
                for el in root.iter()
                if el.tag.endswith("loc") and el.text
            )
            locs = [u for u in joined if u]
            if self.options.local:
                locs = [self._to_local(u) for u in locs]
            if root.tag.endswith("sitemapindex"):
                candidates.extend(locs)
            else:
                found.extend(locs)
        return found

    def _to_local(self, url: str) -> str:
        parts = urlsplit(url)
        return self.origin + (parts.path or "/") + (f"?{parts.query}" if parts.query else "")

    def _resolve_start(self) -> None:
        """Follow redirects of the start URL (http -> https, example.com ->
        www.example.com, / -> /en/) and crawl the site it ends up on."""
        resp = self.fetcher.fetch(self.start_url)
        self.responses[self.start_url] = resp
        if resp.ok and resp.redirects:
            final = normalize(resp.final_url)
            if final != self.start_url:
                self.progress(f"start URL redirects to {final}")
                self.start_url = final
                self.origin = origin(final)
                self.responses[final] = resp

    # -- crawling ------------------------------------------------------------

    def crawl(self) -> Report:
        started = time.monotonic()
        self._resolve_start()
        report = Report(start_url=self.start_url)
        declared_sitemaps = self._load_robots()

        queue: list[str] = [self.start_url]
        if self.options.use_sitemap and self.options.site_checks:
            for loc in self._load_sitemaps(declared_sitemaps):
                if self.is_internal(loc):
                    queue.append(normalize(loc))
                    self._from_sitemap.add(normalize(loc))
        queued = set()
        frontier = []
        for u in queue:
            if u not in queued and not self.is_excluded(u) and self.allowed_by_robots(u):
                queued.add(u)
                frontier.append(u)

        while frontier:
            budget = self.options.max_pages - len(report.pages)
            if budget <= 0:
                report.skipped.extend(frontier)
                break
            batch, rest = frontier[:budget], frontier[budget:]
            report.skipped.extend(rest)
            self.progress(f"fetching {len(batch)} page(s)")
            self._fetch_many(batch)
            frontier = []
            for url in batch:
                resp = self.responses[url]
                if not resp.ok or not resp.is_html:
                    continue
                final = normalize(resp.final_url)
                if final != url and not self.is_internal(final):
                    continue  # redirected off-site
                digest = hashlib.sha256(resp.body).hexdigest()
                alias = self._by_digest.get(digest) or (final in self.documents and final)
                if alias:
                    # Same document under another URL (e.g. /about and
                    # /about.html, or a redirect): check it only once.
                    self.documents[url] = self.documents[alias]
                    continue
                doc = parse_html(resp.text())
                self.documents[url] = self.documents[final] = doc
                self._by_digest[digest] = final
                report.pages.append(final)
                self.issues.extend(R.run_page_checks(R.Page(final, doc, local=self.options.local)))
                if _is_noindex(resp.x_robots_tag):
                    self.issues.append(
                        Issue(
                            R.NOINDEX.id,
                            R.NOINDEX.severity,
                            final,
                            f"X-Robots-Tag header: {resp.x_robots_tag}.",
                        )
                    )
                for link in self._extract_links(final, doc):
                    self.links.append(link)
                    if (
                        link.kind == "link"
                        and self.is_internal(link.target)
                        and link.target not in queued
                        and not self.is_excluded(link.target)
                        and self.allowed_by_robots(link.target)
                    ):
                        queued.add(link.target)
                        frontier.append(link.target)

        if self.start_url in self.responses and not self.responses[self.start_url].ok:
            resp = self.responses[self.start_url]
            self.issues.append(
                Issue(
                    R.HTTP_ERROR.id,
                    R.HTTP_ERROR.severity,
                    self.start_url,
                    f"Start page failed: {resp.describe_failure()}.",
                )
            )
        for url in self._from_sitemap:
            sitemap_resp = self.responses.get(url)
            if sitemap_resp is not None and not sitemap_resp.ok:
                self.issues.append(
                    Issue(
                        R.HTTP_ERROR.id,
                        R.HTTP_ERROR.severity,
                        url,
                        f"URL listed in the sitemap failed: {sitemap_resp.describe_failure()}.",
                    )
                )

        self._check_links()
        if self.options.site_checks:
            self._site_checks(report)

        report.issues = sorted(
            set(self.issues), key=lambda i: (i.url, i.line or 0, -i.severity, i.rule, i.message)
        )
        report.checked_links = len({lk.target for lk in self.links})
        report.duration = time.monotonic() - started
        return report

    def _extract_links(self, page_url: str, doc: Document) -> Iterable[_Link]:
        base = _base_url(doc, page_url)
        for el in doc.iter("a", "area"):
            href = el.attrs.get("href")
            if href is None:
                continue
            link = self._make_link(page_url, base, href, el, "link")
            if link:
                yield link
        if self.options.check_resources:
            for el, value in R.resource_urls(doc):
                link = self._make_link(page_url, base, value, el, "resource")
                if link:
                    yield link

    def _make_link(self, page: str, base: str, raw: str, el: Element, kind: str) -> _Link | None:
        raw = raw.strip()
        if not raw or raw.lower().startswith(SKIP_SCHEMES):
            return None
        try:
            absolute = urljoin(base, raw)
            if urlsplit(absolute).scheme not in ("http", "https"):
                return None
            target = normalize(absolute)
        except ValueError as exc:
            info = R.BROKEN_RESOURCE if kind == "resource" else R.BROKEN_LINK
            self.issues.append(
                Issue(
                    info.id,
                    info.severity,
                    page,
                    f"{raw}: invalid URL ({exc}).",
                    el.line or None,
                    el.snippet(),
                )
            )
            return None
        _, fragment = urldefrag(absolute)
        return _Link(page, target, fragment, raw, el, kind)

    # -- link checks -----------------------------------------------------------

    def _check_links(self) -> None:
        internal = [lk for lk in self.links if self.is_internal(lk.target)]
        external = [lk for lk in self.links if not self.is_internal(lk.target)]

        # Internal targets that were not crawled (non-HTML files, pages over the
        # limit, excluded or robots-blocked pages) are checked without parsing.
        self._fetch_many(
            (lk.target for lk in internal if not self.is_excluded(lk.target)), check_only=True
        )
        if self.options.external:
            self.progress(f"checking {len({lk.target for lk in external})} external URL(s)")
            self._fetch_many(
                (lk.target for lk in external if not self.is_excluded(lk.target)), check_only=True
            )

        for lk in self.links:
            resp = self.responses.get(lk.target)
            if resp is None:
                continue
            internal_link = self.is_internal(lk.target)
            if not resp.ok:
                if not internal_link and resp.status in UNVERIFIABLE_STATUS:
                    continue  # rate limited or bot-blocked: not proof of a broken link
                if lk.kind == "resource" and (internal_link or self.options.external):
                    info = R.BROKEN_RESOURCE
                elif internal_link:
                    info = R.BROKEN_LINK
                else:
                    info = R.BROKEN_EXTERNAL_LINK
                self.issues.append(
                    self._link_issue(info, lk, f"{lk.raw} -> {resp.describe_failure()}.")
                )
                continue
            if internal_link and lk.kind == "link" and resp.redirects:
                final = normalize(resp.final_url)
                if final != lk.target:
                    self.issues.append(
                        self._link_issue(
                            R.REDIRECTED_LINK,
                            lk,
                            f"{lk.raw} redirects to {self._short(resp.final_url)}.",
                        )
                    )
            if lk.kind == "link" and lk.fragment and internal_link:
                self._check_fragment(lk)

    def _check_fragment(self, lk: _Link) -> None:
        fragment = unquote(lk.fragment)
        if fragment.lower() == "top" or fragment.startswith(("!", ":~:")):
            return  # "#top" scrolls to the top; "#!" routes; text fragments
        doc = self.documents.get(lk.target)
        if doc is None:
            return  # not parsed (non-HTML or not crawled); cannot verify
        if fragment not in doc.anchor_targets():
            self.issues.append(
                self._link_issue(
                    R.BROKEN_ANCHOR, lk, f"{lk.raw}: no element with id or name {fragment!r}."
                )
            )

    @staticmethod
    def _link_issue(info: R.RuleInfo, lk: _Link, message: str) -> Issue:
        return Issue(
            info.id, info.severity, lk.page, message, lk.element.line or None, lk.element.snippet()
        )

    def _short(self, url: str) -> str:
        if self.is_internal(url):
            parts = urlsplit(url)
            return parts.path + (f"?{parts.query}" if parts.query else "")
        return url

    # -- site checks ------------------------------------------------------------

    def _site_checks(self, report: Report) -> None:
        if not report.pages:
            return  # the site could not be loaded; the http-error says why
        if not self._robots_found:
            self.issues.append(
                Issue(
                    R.ROBOTS_MISSING.id,
                    R.ROBOTS_MISSING.severity,
                    self.origin + "/robots.txt",
                    "No robots.txt found.",
                )
            )
        if not self._sitemap_found:
            self.issues.append(
                Issue(
                    R.SITEMAP_MISSING.id,
                    R.SITEMAP_MISSING.severity,
                    self.origin + "/sitemap.xml",
                    "No sitemap.xml found (checked /sitemap.xml and robots.txt).",
                )
            )

        titles: dict[str, list[str]] = defaultdict(list)
        descriptions: dict[str, list[str]] = defaultdict(list)
        for url in report.pages:
            doc = self.documents[url]
            title = next(
                (t for t in doc.iter("title") if not any(a.tag == "svg" for a in t.ancestors())),
                None,
            )
            if title is not None and title.text():
                titles[title.text()].append(url)
            for meta in doc.iter("meta"):
                if (meta.get("name") or "").lower() == "description":
                    content = (meta.get("content") or "").strip()
                    if content:
                        descriptions[content].append(url)
                    break
        for info, groups, label in (
            (R.TITLE_DUPLICATE, titles, "Title"),
            (R.DESCRIPTION_DUPLICATE, descriptions, "Meta description"),
        ):
            for text, urls in groups.items():
                if len(urls) > 1:
                    for url in urls:
                        others = [self._short(u) for u in urls if u != url]
                        shown = ", ".join(others[:3]) + (" …" if len(others) > 3 else "")
                        self.issues.append(
                            Issue(
                                info.id,
                                info.severity,
                                url,
                                f"{label} {text[:60]!r} is also used by {shown}.",
                            )
                        )


def run(
    start_url: str,
    options: Options | None = None,
    fetcher: Fetcher | None = None,
    progress: Callable[[str], None] | None = None,
) -> Report:
    return Crawler(start_url, options, fetcher, progress).crawl()
