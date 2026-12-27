"""Serve the standalone turn recovery component preview on localhost.

Run: .venv/bin/python preview_turn_recovery.py
Open: http://127.0.0.1:8765
Stop with Ctrl+C. The demo actions only emit browser events.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from freeda_app.runtime.turn_recovery_component import render_preview_document


class PreviewHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        scenario = parse_qs(urlparse(self.path).query).get("scenario", ["timeout"])[0]
        content = render_preview_document(scenario).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format: str, *args: object) -> None:
        # Keep the preview quiet; it handles synthetic data only.
        return


if __name__ == "__main__":
    server = HTTPServer(("127.0.0.1", 8765), PreviewHandler)
    print("Freeda recovery-actions preview: http://127.0.0.1:8765  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
