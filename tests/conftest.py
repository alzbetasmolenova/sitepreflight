from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from sitepreflight.serve import serve_directory

SITE = Path(__file__).parent / "site"

Route = tuple[int, dict[str, str], bytes]


@pytest.fixture(scope="session")
def site_url() -> Iterator[str]:
    with serve_directory(SITE) as url:
        yield url


class RoutedServer:
    """A tiny HTTP server whose responses are defined per test."""

    def __init__(self) -> None:
        self.routes: dict[str, Callable[[str], Route] | Route] = {}
        self.requests: list[tuple[str, str]] = []
        routes, requests = self.routes, self.requests

        class Handler(BaseHTTPRequestHandler):
            def _serve(self, send_body: bool) -> None:
                requests.append((self.command, self.path))
                route = routes.get(self.path)
                if route is None:
                    status, headers, body = 404, {"Content-Type": "text/html"}, b"not found"
                elif callable(route):
                    status, headers, body = route(self.command)
                else:
                    status, headers, body = route
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if send_body:
                    self.wfile.write(body)

            def do_GET(self) -> None:
                self._serve(True)

            def do_HEAD(self) -> None:
                self._serve(False)

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def html(self, path: str, body: str, status: int = 200) -> None:
        self.routes[path] = (status, {"Content-Type": "text/html; charset=utf-8"}, body.encode())

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def server() -> Iterator[RoutedServer]:
    s = RoutedServer()
    yield s
    s.close()


DESCRIPTION = "A description that is long enough to satisfy the length check easily."


def page(
    body: str = "",
    head: str = "",
    lang: str = "en",
    title: str = "A reasonable page title",
    description: str = DESCRIPTION,
    viewport: str = "width=device-width, initial-scale=1",
) -> str:
    """A page that passes every page rule unless the arguments break one."""
    return f"""<!DOCTYPE html><html lang="{lang}"><head>
<meta charset="utf-8"><meta name="viewport" content="{viewport}">
<title>{title}</title>
<meta name="description" content="{description}">
{head}</head><body><h1>Heading</h1>{body}</body></html>"""
