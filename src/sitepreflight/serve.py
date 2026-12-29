"""Serve a directory of built static files so it can be checked before deploy."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit


class _Handler(SimpleHTTPRequestHandler):
    """Static file handler that also resolves "pretty" URLs.

    Many static site generators and hosts (Netlify, Vercel, Cloudflare Pages,
    GitHub Pages) serve ``/about`` from ``about.html``; do the same so that
    such links are not reported as broken.
    """

    def translate_path(self, path: str) -> str:
        fs_path = super().translate_path(path)
        if not os.path.exists(fs_path):
            url_path = unquote(urlsplit(path).path)
            if not url_path.endswith("/") and os.path.isfile(fs_path + ".html"):
                return fs_path + ".html"
        return fs_path

    def list_directory(self, path: str | os.PathLike[str]) -> None:
        # Static hosts return 404 for folders without an index file; do the
        # same instead of generating a listing page.
        self.send_error(404, "Not Found")
        return None

    def log_message(self, format: str, *args: object) -> None:
        pass  # keep the CLI output clean


@contextmanager
def serve_directory(directory: str | Path) -> Iterator[str]:
    """Serve ``directory`` on a random local port and yield its base URL."""
    root = Path(directory).resolve()
    if not root.is_dir():
        raise NotADirectoryError(f"not a directory: {directory}")
    handler = partial(_Handler, directory=str(root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        yield f"http://127.0.0.1:{port}/"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
