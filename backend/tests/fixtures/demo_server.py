"""Lightweight local HTTP server for the synthetic TestMate demo app."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading

DEMO_APP_DIR = Path(__file__).resolve().parent / "demo_app"


class _QuietHandler(SimpleHTTPRequestHandler):
    """Serve static fixture files without noisy per-request stderr logs."""

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@contextmanager
def run_demo_server() -> Iterator[str]:
    """Start the local demo app on an ephemeral 127.0.0.1 port and stop cleanly."""
    handler = partial(_QuietHandler, directory=str(DEMO_APP_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
