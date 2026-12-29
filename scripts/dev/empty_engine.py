#!/usr/bin/env python3
"""An inference engine with no models, for a test copy (SIP-0120, #3912).

SquadOps starts no cycle on a box whose engine it can't read (SIP-0109 §9.3), and a copy has none:
its squad answers from a recorded script. This answers the two questions that rule asks, which
models are held and which are loaded, with none, in Ollama's own form. Whatever asks it for an
answer is refused and named in its log, which ``test_copy.py`` reads: a scripted cycle asks nothing.

    python3 scripts/dev/empty_engine.py [port]
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

#: The start of a log line that says a model was asked for something.
ASKED = "ASKED FOR A MODEL"
LISTINGS = ("/api/tags", "/api/ps")


class EmptyEngine(BaseHTTPRequestHandler):
    def _answer(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path in LISTINGS:
            self._answer(200, {"models": []})
        else:
            self._answer(404, {"error": f"an engine with no models has no {self.path}"})

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        print(f"{ASKED}: {self.path}", flush=True)
        self._answer(404, {"error": "this test copy has no model: its squad is scripted"})

    def log_message(self, format: str, *args: object) -> None:
        """Nothing for a listing: a health check asks one every few seconds."""


def main(argv: list[str]) -> int:
    port = int(argv[1]) if len(argv) > 1 else 11434
    with ThreadingHTTPServer(("0.0.0.0", port), EmptyEngine) as server:
        print(f"an engine with no models answers on port {server.server_address[1]}", flush=True)
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
