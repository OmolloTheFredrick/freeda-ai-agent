"""The serving shell — the UI as a running thing, demo-grade and honest about it.

The surfaces render HTML; this module is what serves it. One stdlib server,
no framework, no build step: the home page composes from the scan over real
loop state, card actions route through the interactions layer (never around
it), and every page carries the prototype banner because a demo that looks
like production is a lie with good typography.

Run:  python -m freeda_core.ihsan_personas.server [port]
Then: http://localhost:8765/
"""
from __future__ import annotations

import json
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from .interactions import CardActions
from .items import Item
from .daily_loop import DailyLoop
from .surfaces.home import render_home

BANNER = ('<div class="prototype-banner" style="background:#8a6d1d;color:#fff;padding:4px 8px;'
          'font-family:sans-serif">Offline prototype — nothing here sends, signs, releases or deletes '
          'anything real.</div>')


def compose_home(loop: DailyLoop, today: date) -> str:
    """The home page as served: real loop state through the real scan."""
    scan = loop.tick(today)
    return BANNER + render_home(scan)


def handle_action(loop: DailyLoop, actions: CardActions, item_id: str, action: str,
                  today: date) -> dict:
    """An action click never bypasses the interactions layer — the four
    actions are closed, and what they do is what they always do."""
    from datetime import timedelta
    snooze = today + timedelta(days=1) if action == "remind-me-later" else None
    result = actions.act(item_id, action, actor="ceo", snooze_until=snooze, on=str(today))
    return {"outcome": getattr(result, "outcome", str(result)), "item": item_id, "action": action}


def make_handler(loop: DailyLoop, actions: CardActions, today: date):
    class ShellHandler(BaseHTTPRequestHandler):
        def _send_html(self, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 - stdlib naming
            if self.path in ("/", "/home"):
                self._send_html(compose_home(loop, today))
            else:
                self.send_error(404)

        def do_POST(self) -> None:  # noqa: N802 - stdlib naming
            if self.path == "/action":
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                outcome = handle_action(loop, actions, str(payload.get("item", "")),
                                        str(payload.get("action", "")), today)
                body = json.dumps(outcome).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

        def log_message(self, *_args) -> None:
            pass  # quiet — the audit journal is the record, not stdout

    return ShellHandler


def build_demo_loop(state_root: Path | str, today: date) -> DailyLoop:
    """A seeded loop for the demo — clearly synthetic, visibly real machinery."""
    loop = DailyLoop(state_root)
    if not loop.items():
        loop.add_item(Item(item_id="demo-payment", function="my-office", type_label="approval",
                           title="Supplier payment — vetting evidence attached", urgency="critical",
                           needs_ceo=True))
        loop.add_item(Item(item_id="demo-message", function="governance", type_label="message",
                           title="Message from the audit chair", urgency="important", needs_ceo=True))
        loop.add_item(Item(item_id="demo-deadline", function="investments", type_label="deadline",
                           title="Fisheries memo — IC meets Thursday", urgency="routine",
                           needs_ceo=True, due=today))
    return loop


def serve(state_root: Path | str = ".ihsan-demo", port: int = 8765, today: date | None = None) -> None:
    today = today or date.today()
    loop = build_demo_loop(Path(state_root), today)
    actions = CardActions(loop)
    server = HTTPServer(("127.0.0.1", port), make_handler(loop, actions, today))
    print(f"Ihsan offline prototype on http://127.0.0.1:{port}/ — demo-grade; nothing real leaves it")
    server.serve_forever()


if __name__ == "__main__":
    import sys
    serve(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
