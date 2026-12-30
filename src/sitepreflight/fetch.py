"""HTTP fetching with the standard library."""

from __future__ import annotations

import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException
from urllib.parse import quote, urlsplit, urlunsplit

from . import __version__
from .models import Response

USER_AGENT = f"sitepreflight/{__version__} (+https://github.com/alzbetasmolenova/sitepreflight)"
MAX_BODY = 5 * 1024 * 1024  # do not read more than 5 MB of any page


_PATH_SAFE = "/%:@!$&'()*+,;=~"
_QUERY_SAFE = "/%:@!$&'()*+,;=~?"


def to_uri(url: str) -> str:
    """Make a URL as written in HTML safe to request: percent-encode spaces and
    non-ASCII characters in the path and query and IDNA-encode the host, as
    browsers do."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    try:
        host.encode("ascii")
    except UnicodeEncodeError:
        host = host.encode("idna").decode("ascii")
    netloc = f"[{host}]" if ":" in host else host
    if parts.port:
        netloc += f":{parts.port}"
    if parts.username:
        netloc = f"{parts.username}@{netloc}"
    return urlunsplit(
        (
            parts.scheme,
            netloc,
            quote(parts.path, safe=_PATH_SAFE),
            quote(parts.query, safe=_QUERY_SAFE),
            "",
        )
    )


def _wants_body(content_type: str) -> bool:
    kind = content_type.split(";")[0].strip().lower()
    return kind in (
        "",
        "text/html",
        "application/xhtml+xml",
        "text/plain",
        "application/xml",
        "text/xml",
    )


def _is_loopback(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return host in ("localhost", "::1") or host.startswith("127.")


class _RecordingRedirects(urllib.request.HTTPRedirectHandler):
    def __init__(self) -> None:
        super().__init__()
        self.chain: list[str] = []

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.chain.append(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Fetcher:
    def __init__(self, timeout: float = 10.0, user_agent: str = USER_AGENT) -> None:
        self.timeout = timeout
        self.user_agent = user_agent
        self.ssl_context = ssl.create_default_context()

    def fetch(self, url: str, method: str = "GET", read_body: bool = True) -> Response:
        redirects = _RecordingRedirects()
        handlers: list[urllib.request.BaseHandler] = [
            redirects,
            urllib.request.HTTPSHandler(context=self.ssl_context),
        ]
        if _is_loopback(url):
            # The local server for directory checks runs on 127.0.0.1. A proxy
            # from HTTP(S)_PROXY cannot reach it, so never send it through one.
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers)
        try:
            request_url = to_uri(url)
        except (ValueError, UnicodeError) as exc:
            return Response(url=url, final_url=url, status=0, error=f"invalid URL: {exc}")
        req = urllib.request.Request(
            request_url,
            method=method,
            headers={"User-Agent": self.user_agent, "Accept": "text/html,*/*;q=0.8"},
        )
        start = time.monotonic()
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                content_type = resp.headers.get("Content-Type", "")
                body = b""
                if read_body and method != "HEAD" and _wants_body(content_type):
                    body = resp.read(MAX_BODY)
                return Response(
                    url=url,
                    final_url=resp.geturl(),
                    status=resp.status,
                    content_type=content_type,
                    body=body,
                    redirects=redirects.chain,
                    elapsed=time.monotonic() - start,
                    x_robots_tag=", ".join(resp.headers.get_all("X-Robots-Tag") or []),
                )
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                # urllib gives up on redirect loops and after 10 redirects.
                return Response(
                    url=url,
                    final_url=exc.geturl() or url,
                    status=exc.code,
                    error=f"too many redirects or redirect loop (HTTP {exc.code})",
                    redirects=redirects.chain,
                    elapsed=time.monotonic() - start,
                )
            return Response(
                url=url,
                final_url=exc.geturl() or url,
                status=exc.code,
                content_type=exc.headers.get("Content-Type", "") if exc.headers else "",
                redirects=redirects.chain,
                elapsed=time.monotonic() - start,
            )
        except (urllib.error.URLError, HTTPException, OSError, ValueError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, socket.timeout | TimeoutError):
                reason = "timed out"
            return Response(
                url=url,
                final_url=url,
                status=0,
                error=f"request failed: {reason}",
                redirects=redirects.chain,
                elapsed=time.monotonic() - start,
            )

    def check(self, url: str) -> Response:
        """Check that a URL resolves, preferring a cheap HEAD request.

        Some servers reject or mishandle HEAD (405, 403, 404, 501, timeouts),
        so any failure is confirmed with a GET without reading the body.
        """
        resp = self.fetch(url, method="HEAD", read_body=False)
        if not resp.ok:
            resp = self.fetch(url, method="GET", read_body=False)
        return resp
