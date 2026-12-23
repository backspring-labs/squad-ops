#!/usr/bin/env python3
"""Print the full rendered request a generation was sent, by its generation id (#1756).

LangFuse displays a prompt cut at ``MAX_OBSERVABILITY_TEXT_LENGTH``. A longer one is kept whole,
redacted and compressed, in the generation's metadata (``squadops.telemetry.full_text``). This
reads it back through LangFuse's public API and prints it, or the display text when the prompt fit
under the cap.

    python scripts/dev/read_full_prompt.py <generation_id> [--out FILE]

``langfuse_api.py`` names the settings its host and keys come from.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from squadops.telemetry.full_text import FULL_PROMPT_KEY, FullTextUnreadable, decode_full_text

sys.path.insert(0, str(Path(__file__).resolve().parent))
import langfuse_api  # noqa: E402


def full_prompt(observation: Mapping[str, Any]) -> str:
    """The whole request: the stored full text when the prompt was longer than the cap, otherwise
    the display text, which then holds all of it."""
    metadata = observation.get("metadata") or {}
    stored = metadata.get(FULL_PROMPT_KEY) if isinstance(metadata, Mapping) else None
    if stored is not None:
        return decode_full_text(stored)
    shown = observation.get("input")
    return shown if isinstance(shown, str) else json.dumps(shown)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("generation_id")
    parser.add_argument("--out", type=Path, help="write the request here instead of stdout")
    args = parser.parse_args(argv)
    connection = langfuse_api.connection()
    if connection is None:
        print(langfuse_api.NO_KEYS, file=sys.stderr)
        return 2
    try:
        observation = langfuse_api.get(f"observations/{args.generation_id}", **connection)
        text = full_prompt(observation)
    except urllib.error.HTTPError as e:
        print(f"LangFuse answered {e.code} for generation {args.generation_id}", file=sys.stderr)
        return 1
    except FullTextUnreadable as e:
        print(f"generation {args.generation_id}: {e}", file=sys.stderr)
        return 1
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"{len(text)} characters written to {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
