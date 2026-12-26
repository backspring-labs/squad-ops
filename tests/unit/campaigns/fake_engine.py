"""A small engine that tells its clients apart the way TensorFold 0.6.6 does (SIP-0109 §24fv).

It is a real HTTP server that reads the real key file on every request, so a test that switches a
client enters at the caller and sees what the client would. The rules are its
``server/authentication.py``, ``auth_http.py`` and ``metrics.py``: a line is stripped, ``#`` starts a
comment, a file it can't read refuses everybody, and every reply is counted by label and status.
"""

from __future__ import annotations

import re
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SQUAD, SUPERVISOR, OTHER = "k-squad-1111", "k-seer-2222", "k-gull-3333"

#: The squad's own line as the deploy writes it, then two switchable ones.
KEY_FILE = f"squadops: {SQUAD}\n \tseer: {SUPERVISOR}\n \tgull: {OTHER}\n"


class FakeEngine:
    def __init__(self, key_file: Path) -> None:
        self.key_file = key_file
        self.replies: dict[tuple[str, int], int] = {}
        self.generated = 0
        self.in_flight = 0
        #: Labels it goes on answering whatever its file says, as one that never read it again would.
        self.deaf_to: set[str] = set()
        self.down = False
        engine = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802 — the server's own name
                engine._answer(self)

            def log_message(self, *_args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def restart(self) -> None:
        self.replies, self.generated, self.in_flight = {}, 0, 0

    def _keys(self) -> dict[str, str]:
        keys = {}
        for line in self.key_file.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            label, colon, key = line.partition(":")
            if not colon:
                label, key = f"file-{len(keys) + 1}", line
            if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", label.strip()):
                return {}
            keys[key.strip()] = label.strip()
        return keys

    def _answer(self, request) -> None:
        asked = request.headers.get("Authorization", "").removeprefix("Bearer ")
        label = self._keys().get(asked) or next(
            (name for name in self.deaf_to if asked == {"gull": OTHER, "seer": SUPERVISOR}[name]),
            None,
        )
        open_route = request.path == "/health"
        status = 500 if self.down else 200 if label or open_route else 401
        body = self._metrics() if request.path == "/metrics" and status == 200 else "{}"
        pair = (label or "unauthenticated", status)
        self.replies[pair] = self.replies.get(pair, 0) + 1
        request.send_response(status)
        request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        request.wfile.write(body.encode())

    def _metrics(self) -> str:
        counted = "".join(
            f'tensorfold:requests_total{{key="{key}",status="{status}"}} {n}\n'
            for (key, status), n in sorted(self.replies.items())
        )
        return (
            f"{counted}tensorfold:requests_running {self.in_flight}\n"
            "tensorfold:requests_waiting 0\n"
            f"tensorfold:generation_tokens_total {self.generated}\n"
            f"tensorfold:num_requests_running {self.in_flight}\n"
        )

    def ask(self, key: str, path: str = "/v1/models") -> int:
        """The status a client with ``key`` gets now."""
        request = urllib.request.Request(  # noqa: S310 — this server, on loopback
            f"{self.url}{path}", headers={"Authorization": f"Bearer {key}"}
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:  # noqa: S310
                return answer.status
        except urllib.error.HTTPError as e:
            return e.code
