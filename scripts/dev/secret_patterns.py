"""What a credential looks like, for whoever can't know its value. Standard library only, because the
host of an engineering session reads it outside any SquadOps environment (SIP-0120 §3.8)."""

from __future__ import annotations

import re

PATTERNS: dict[str, re.Pattern[str]] = {
    "langfuse key": re.compile(r"\b[ps]k-lf-[0-9A-Za-z-]{8,}"),
    "api key (sk-)": re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    # The supervisor's own token, or an app's that lasts an hour: neither is in the deploy's env.
    "github token": re.compile(
        r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})", re.ASCII
    ),
}
