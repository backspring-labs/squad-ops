"""When a streamed call's first token came back (#3356).

Every adapter's stream times it the same way, so an engine's figure can be compared with another's:
from when the request was sent, to the first piece of the reasoning or the answer that has text.
A frame that carries none (a role, an empty delta, the usage) isn't a token.
"""

from __future__ import annotations

import time


class FirstToken:
    """Made as the request is sent; ``saw`` is told each piece of text as it arrives."""

    def __init__(self) -> None:
        self._sent = time.monotonic()
        #: Seconds from the request to the first token; ``None`` until one arrives.
        self.seconds: float | None = None

    def saw(self, *pieces: str | None) -> None:
        if self.seconds is None and any(pieces):
            self.seconds = time.monotonic() - self._sent
