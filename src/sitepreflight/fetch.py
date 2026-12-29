"""HTTP fetching with the standard library."""

from __future__ import annotations

import socket
import ssl
import time
import urllib.error
import urllib.request
from http.client import HTTPException

from . import __version__
from .models import Response

USER_AGENT = f"sitepreflight/{__version__} (+https://github.com/alzbetasmolenova/sitepreflight)"
MAX_BODY = 5 * 1024 * 1024  # do not read more than 5 MB of any page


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
        opener = urllib.request.build_opener(
            redirects, urllib.request.HTTPSHandler(context=self.ssl_context)
        )
        req = urllib.request.Request(
            url,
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
                )
        except urllib.error.HTTPError as exc:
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

        Some servers reject HEAD (405/403/501) or mishandle it, so fall back
        to GET without keeping the body.
        """
        resp = self.fetch(url, method="HEAD", read_body=False)
        if resp.error is not None or resp.status in (400, 403, 405, 406, 429, 501):
            resp = self.fetch(url, method="GET", read_body=False)
        return resp
