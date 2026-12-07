"""Fenced code block parser for build handler output.

Extracts tagged fenced code blocks from LLM responses into structured
file records. Used by DevelopmentDevelopHandler, BuilderAssembleHandler,
and QATestHandler to parse multi-file output.

Recognized formats, in priority order (most explicit first):

1. Strict tagged fence — ``` ``` <language>:<filepath>``` ```. A redundant
   ``path:``/``file:`` label wedged before the path (#431 —
   ``` ```python:path:backend/main.py``` ```) is stripped; the residual colon
   would otherwise fail the safety check and drop the whole file.
2. Filename in language slot for special names — ``` ``` Dockerfile``` ```,
   ``` ``` Makefile``` ```, etc.
3. Filename heading immediately preceding the fence — ``#`` through ``######``
   ending in a path-like token (``models.py``, ``backend/main.py``,
   ``Dockerfile``).
4. First-line filename comment inside the fence — ``# path/to/file.py`` or
   ``// path/to/file.py`` as the first line of the body. The comment line
   is stripped from the extracted content.
5. First-line path *prefix* inside the fence (#470) — a bare ``` ```<lang>``` ```
   fence whose first body line is ``path/to/file.py:<code>`` (the path as a
   colon-prefix of the first code line, not a comment). The ``path:`` prefix is
   stripped and the code after the colon becomes the first content line. Because
   this variant carries no comment/heading marker, the path is accepted only when
   it contains ``/`` or ends in a known source extension — a guard prose like
   ``note:todo`` can't trip.
6. Bare filename alone on the first body line (#502) — the whole first line is
   the path, nothing else: ``` ```jsx``` ``` then ``frontend/src/api.js`` on its
   own line, then code. Same acceptance guard as #470 (contains ``/``, known
   source extension, or special name). A lone path line is not valid code in any
   emitted language, so stripping it never eats real content.
7. A labelled path comment just before the fence (SIP-0118 S6) — ``-- path: x.luau``
   (or ``//``/``#``) on its own line, within a few lines above a fence no other
   strategy resolves. Tried last, so nothing that resolves today is read differently.

**The unfenced form** (SIP-0118 S6): a response with no fence at all, whose files are
separated by labelled path comments. Read only when no fence is present. A Luau model
emitted both this and strategy 7's shape on a three-file change, and each dropped the task.

Models naturally drift between these formats; the parser tolerates all of
them so a one-character format slip doesn't drop the whole task on the floor.
The strict format is still the recommended one and round-trips losslessly.

Nested fences (#430): a block's body may itself contain fenced examples —
any markdown deliverable with an embedded ``` ```bash``` ``` snippet, or a
docstring quoting fenced code. A ``` ```<token>``` ``` line inside a block
opens a nested level and a bare ``` ``` ``` ``` closes the innermost one; the
block ends only when the depth returns to zero. Trade-off: a body containing
an *unmatched* tokened opener leaves the block unclosed and it is abandoned
whole — rarer and louder than the silent mid-document clip it replaces.

Implicit close at EOF (#431): a model sometimes drops only the closing
``` ``` ``` ```, leaving a valid header and a complete body that runs to the end
of the response. When the text after an unclosed opener contains *no further
fence markers at all*, the body unambiguously ends at EOF and that is taken as
the close — recovering a file that would otherwise be lost. The no-inner-fence
guard is deliberate: if any fence remains, a close may merely be missing
*between* two files, and abandoning the opener is safer than swallowing the next
file's content into this one.

**The deletion form** (#2612, SIP-0112 H.23): a strict fence whose language slot is ``delete``,
naming the path to remove, with nothing inside::

    ```delete:tally/legacy_report.py
    ```

It is never a file: :func:`extract_fenced_files` leaves it out, so no caller writes an empty file
for it, and says so in its log unless the caller takes deletions (``deletions_taken``). A caller
that takes them reads them with :func:`extract_fenced_deletions`, which reads a body under the
fence, or an unsafe path, as malformed and names it rather than guessing.

Part of SIP-Enhanced-Agent-Build-Capabilities, Phase 1.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass

from squadops.capabilities.handlers.impl._json_extraction import _strip_think_blocks

logger = logging.getLogger(__name__)

#: The fence language that marks a deletion (``delete:<path>``, #2612).
DELETION_FENCE_LANGUAGE = "delete"
#: Why a deletion fence could not be read.
MALFORMED_DELETION_UNSAFE_PATH = "unsafe_path"
MALFORMED_DELETION_WITH_CONTENT = "deletion_with_content"

# Strict format header: ```<lang>:<path>
_STRICT_HEADER_RE = re.compile(r"^```(\w+):(\S+)\s*$", re.MULTILINE)

# Any fence line: ```<token> where <token> may be empty. Models sometimes
# emit a bare ``` immediately after a filename heading (``## Dockerfile``
# then ``` ```\n...```\n`` `), so we cannot require a non-empty language
# slot. The open/close ambiguity of a bare ``` is resolved by depth
# tracking in _find_block_close: a tokened fence opens a nested level, a
# bare fence closes the innermost one.
_OPEN_FENCE_RE = re.compile(r"^```(\S*)\s*$", re.MULTILINE)

# Markdown heading whose text is a path-like token. Accepts headings of the
# form "## models.py", "### `backend/main.py`", "# Dockerfile". Requires
# either an extension (e.g. ``.py``) or a known special name so prose
# headings like "## Implementation Notes" don't match.
_SPECIAL_NAMES = ("Dockerfile", "Makefile", "Rakefile", "Gemfile", "Procfile")
_SPECIAL_NAMES_RE = "|".join(_SPECIAL_NAMES)
_HEADING_RE = re.compile(
    rf"^#{{1,6}}\s+`?(?P<path>[\w./-]+\.[a-zA-Z0-9]+|{_SPECIAL_NAMES_RE})`?\s*$",
    re.MULTILINE,
)

# First line of fence body containing a filename inside a comment. Recognizes
# Python/shell ``#``, C/JS ``//``, SQL and Luau ``--``, and C-block ``/*`` openers, with an
# optional ``path:`` label (``-- path: src/Shared/Log.luau``, the form a Luau prompt asks for;
# SIP-0118 S6). Without the label, ``path`` would be read as the filename and fail its shape.
_FILENAME_COMMENT_RE = re.compile(
    r"^\s*(?:#|//|--|/\*)\s*(?:(?:path|file|filename|filepath)\s*:\s*)?"
    rf"(?P<path>[\w./-]+\.[a-zA-Z0-9]+|{_SPECIAL_NAMES_RE})\b",
    re.IGNORECASE,
)

# A comment line that labels a file outside any fence (SIP-0118 S6, a three-file Luau change):
# ``-- path: src/Server/Services/HarvestService.luau`` on its own line. The label is required, so a
# comment that merely mentions a file never names one. Strategy 7 reads it just before a fence;
# the unfenced form reads a response of nothing but these lines and the code under each.
_LABELED_PATH_LINE_RE = re.compile(
    r"^(?:--|//|#)\s*(?:path|file|filename|filepath)\s*:\s*"
    rf"`?(?P<path>[\w./-]+\.[a-zA-Z0-9]+|{_SPECIAL_NAMES_RE})`?\s*$",
    re.MULTILINE | re.IGNORECASE,
)

# First line of fence body as a bare ``path:code`` prefix (#470). No comment
# marker, so the path is disambiguated from prose by the extension guard below.
_FILENAME_PREFIX_RE = re.compile(
    rf"^(?P<path>[\w./-]+\.[a-zA-Z0-9]+|{_SPECIAL_NAMES_RE}):(?P<rest>.*)$",
)

# Redundant path label a model sometimes wedges into a strict header (#431):
# ``` ```python:path:backend/main.py``` ```. Strategy 1 partitions on the first
# colon and is left with ``path:backend/main.py`` as the filename — the residual
# colon then trips ``_path_is_safe`` and the whole file is dropped. A real path
# can never contain a colon, so a leading ``path:``/``file:`` label is always
# spurious and safe to strip.
_PATH_LABEL_RE = re.compile(r"^(?:path|file|filename|filepath)\s*:\s*", re.IGNORECASE)

# Source/deliverable extensions the build handlers emit — the guard that lets an
# unmarked ``path:code`` first line (#470) be read as a filename without
# mis-reading prose or config values (``example.com:8080``, ``note.txt:`` are
# fine only when path-shaped). A path containing ``/`` is accepted regardless.
_SOURCE_EXTENSIONS = frozenset(
    {
        "py",
        "js",
        "jsx",
        "ts",
        "tsx",
        "mjs",
        "cjs",
        "vue",
        "json",
        "yaml",
        "yml",
        "toml",
        "ini",
        "cfg",
        "env",
        "md",
        "rst",
        "txt",
        "html",
        "htm",
        "css",
        "scss",
        "sh",
        "bash",
        "sql",
        "xml",
        "svg",
        # SIP-0118: a Luau product's sources.
        "luau",
        "lua",
    }
)

#: The language a prompt names on the fence of a file it shows, or asks for on a file's own
#: fence, by the file's extension (#3136). ``qa.test`` named Python on every file that wasn't
#: JavaScript or TypeScript, so a Luau product's sources were shown as Python and its spec was
#: asked for in a Python fence.
_FENCE_LANGUAGE_BY_EXTENSION = {
    "py": "python",
    "js": "javascript",
    "jsx": "javascript",
    "mjs": "javascript",
    "cjs": "javascript",
    "ts": "typescript",
    "tsx": "typescript",
    "luau": "luau",
    "lua": "lua",
    "json": "json",
    "yaml": "yaml",
    "yml": "yaml",
    "toml": "toml",
    "md": "markdown",
    "html": "html",
    "htm": "html",
    "css": "css",
    "sh": "bash",
    "sql": "sql",
}
#: The fence language for a file whose extension the table doesn't hold: the neutral word the
#: build prompts already use, never another language's name.
NEUTRAL_FENCE_LANGUAGE = "text"


def fence_language(path: str) -> str:
    """The language to name on ``path``'s fence: its extension's, or ``NEUTRAL_FENCE_LANGUAGE``
    for one the table doesn't hold or a name with none."""
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return _FENCE_LANGUAGE_BY_EXTENSION.get(extension, NEUTRAL_FENCE_LANGUAGE)


# Filenames that LLMs often emit as the language slot (``` ```Dockerfile``` ```).
_SPECIAL_FILENAMES_AS_LANG = set(_SPECIAL_NAMES)


def _has_source_extension(path: str) -> bool:
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return ext in _SOURCE_EXTENSIONS


def _strip_path_label(filename: str) -> str:
    """#431: drop a redundant ``path:``/``file:`` label from a strict-header
    filename (``python:path:backend/main.py`` → ``backend/main.py``).

    Strictly additive: a well-formed strict filename never starts with one of
    these label words followed by a colon, so conforming headers are untouched;
    only the malformed ones — which ``_path_is_safe`` rejects today — are healed.
    """
    return _PATH_LABEL_RE.sub("", filename, count=1)


_HEADING_PROSE_DISTANCE_LINES = 4
"""Max newline count between a filename heading and the fence it labels.

Accepts ``heading\\nfence`` (1), ``heading\\n\\nfence`` (2), and a short
prose paragraph (≤4) between them. Tighter than this drops legitimate
patterns; looser starts capturing unrelated headings.
"""


def _path_is_safe(path: str) -> bool:
    """Reject absolute paths, traversal segments, and colons (LLM artifacts)."""
    if path.startswith("/"):
        return False
    if ".." in path.split("/"):
        return False
    if ":" in path:
        return False
    return True


def _as_file(content: str) -> str:
    """A fenced body as a file holds it: ending in exactly one newline (#2607). The body runs up to
    the closing fence, so its last newline is the file's own, and stripping it left every emitted
    file without one: an edited file lost the one it had, a diff line nothing asked for. Blank lines
    the model left before the fence are dropped. An empty body stays empty."""
    stripped = content.rstrip("\n")
    return stripped + "\n" if stripped else ""


def _resolve_filename_from_heading(
    response: str,
    fence_start: int,
    last_used_heading_pos: int,
) -> tuple[str | None, int]:
    """Return ``(filename, heading_pos)`` if a filename-shaped heading sits
    just before ``fence_start`` (within ``_HEADING_PROSE_DISTANCE_LINES``
    newlines) and *after* ``last_used_heading_pos``. Otherwise
    ``(None, last_used_heading_pos)``.
    """
    window_start = max(last_used_heading_pos + 1, max(0, fence_start - 500))
    window = response[window_start:fence_start]
    matches = list(_HEADING_RE.finditer(window))
    for match in reversed(matches):
        lines_between = window[match.end() : len(window)].count("\n")
        if lines_between <= _HEADING_PROSE_DISTANCE_LINES:
            # Track the END of the heading line so the next fence's window
            # starts on the line *after* this heading. Tracking the start
            # would let the same heading match again on the next iteration
            # (the regex's ^ anchor still finds the line beginning even
            # one character into the heading text).
            return match.group("path"), window_start + match.end()
    return None, last_used_heading_pos


def _find_block_close(response: str, body_start: int) -> re.Match[str] | None:
    """Find the close fence for a block whose body starts at ``body_start``,
    honoring nesting (#430): a ``` ```<token>``` ``` line inside the body opens
    a nested level, a bare ``` ``` ``` ``` closes the innermost one, and the
    block closes when depth returns to zero. Returns the close-fence match, or
    ``None`` if the block never closes (e.g. an unmatched nested opener).
    """
    depth = 1
    pos = body_start
    while True:
        fence = _OPEN_FENCE_RE.search(response, pos)
        if fence is None:
            return None
        if fence.group(1):
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return fence
        pos = fence.end()


def _is_implicit_eof_close(response: str, body_start: int) -> bool:
    """#431: True when the text from ``body_start`` to EOF is a *clean* single
    unterminated block — it contains no further fence markers at all.

    A model sometimes drops only the closing ``` ``` ```, leaving a valid header
    and a complete body that runs to EOF (real cases: two of three sampled
    extraction losses). When nothing else in the remainder looks like a fence,
    the body unambiguously ends at EOF and the close can be inferred. But if the
    remainder *does* carry a fence, boundaries are ambiguous — a close fence may
    merely be missing *between* two files — so we decline and let the block be
    abandoned rather than risk swallowing the next file's content.
    """
    return _OPEN_FENCE_RE.search(response, body_start) is None


def _resolve_filename_from_first_comment(body: str) -> tuple[str | None, str]:
    """If the first line of ``body`` is a comment containing a filename,
    return ``(filename, body_with_first_line_stripped)``. Otherwise
    ``(None, body)``.
    """
    nl = body.find("\n")
    first_line = body if nl == -1 else body[:nl]
    match = _FILENAME_COMMENT_RE.match(first_line)
    if match is None:
        return None, body
    remainder = "" if nl == -1 else body[nl + 1 :]
    return match.group("path"), remainder


def _resolve_filename_from_first_line_prefix(body: str) -> tuple[str | None, str]:
    """#470: if the first line of ``body`` is ``path:code`` (a filename as a bare
    colon-prefix of the first code line — no comment marker), return
    ``(filename, body_with_the_prefix_stripped)`` so the code after the colon
    becomes the first content line. Otherwise ``(None, body)``.

    Guarded: the path is accepted only when it contains ``/`` or ends in a known
    source extension (or is a special name), so a prose/config first line like
    ``example.com:8080`` is never mistaken for a filename.
    """
    nl = body.find("\n")
    first_line = body if nl == -1 else body[:nl]
    match = _FILENAME_PREFIX_RE.match(first_line)
    if match is None:
        return None, body
    path = match.group("path")
    if not ("/" in path or _has_source_extension(path) or path in _SPECIAL_FILENAMES_AS_LANG):
        return None, body
    rest = match.group("rest")
    remainder = "" if nl == -1 else body[nl + 1 :]
    if nl == -1:
        new_body = rest
    elif rest == "":
        # ``path:`` alone on the first line — the code starts on the next line,
        # so don't prepend an empty first line.
        new_body = remainder
    else:
        new_body = f"{rest}\n{remainder}"
    return path, new_body


def _resolve_filename_from_first_line_bare(body: str) -> tuple[str | None, str]:
    """#502: if the first line of ``body`` is *exactly* a path-shaped token —
    the bare filename on its own line, no comment marker, no colon — return
    ``(filename, body_with_the_line_stripped)``. Otherwise ``(None, body)``.

    Same guard as #470: accepted only when the token contains ``/``, has a known
    source extension, or is a special name. A lone path line is not valid code in
    any language the build handlers emit, so this never eats real content.
    """
    nl = body.find("\n")
    first_line = (body if nl == -1 else body[:nl]).strip()
    if not first_line or " " in first_line or ":" in first_line:
        return None, body
    if not re.fullmatch(rf"[\w./-]+\.[a-zA-Z0-9]+|{_SPECIAL_NAMES_RE}", first_line):
        return None, body
    if not (
        "/" in first_line
        or _has_source_extension(first_line)
        or first_line in _SPECIAL_FILENAMES_AS_LANG
    ):
        return None, body
    remainder = "" if nl == -1 else body[nl + 1 :]
    return first_line, remainder


def _resolve_block(
    response: str,
    fence_start: int,
    token: str,
    body: str,
    last_used_heading_pos: int,
) -> tuple[str | None, str, str, int]:
    """Resolve ``(filename, language, body, last_used_heading_pos)`` for one
    fenced block by trying the resolution strategies in priority order (see the
    module docstring). ``filename`` is ``None`` when no strategy resolves a path.
    ``body`` is returned possibly trimmed (strategies 4-6 strip their first-line
    marker); ``last_used_heading_pos`` advances when strategy 3 consumes a
    heading so it is not reused by a later fence.
    """
    filename: str | None = None
    language: str = token

    if ":" in token:
        # Strategy 1: strict ```<lang>:<path>
        language, _, filename = token.partition(":")
        filename = _strip_path_label(filename)  # #431: heal ```lang:path:<file>
    elif token in _SPECIAL_FILENAMES_AS_LANG:
        # Strategy 2: ```Dockerfile (filename in language slot)
        filename = token
        language = token.lower()
    else:
        # Strategy 3: filename heading immediately preceding the fence
        heading_filename, last_used_heading_pos = _resolve_filename_from_heading(
            response, fence_start, last_used_heading_pos
        )
        if heading_filename is not None:
            filename = heading_filename
        else:
            # Strategy 4: first-line filename comment inside body
            comment_filename, stripped_body = _resolve_filename_from_first_comment(body)
            if comment_filename is not None:
                filename = comment_filename
                body = stripped_body
            else:
                # Strategy 5 (#470): first-line ``path:code`` prefix inside body
                prefix_filename, prefixed_body = _resolve_filename_from_first_line_prefix(body)
                if prefix_filename is not None:
                    filename = prefix_filename
                    body = prefixed_body
                else:
                    # Strategy 6 (#502): bare filename alone on the first line
                    bare_filename, bare_body = _resolve_filename_from_first_line_bare(body)
                    if bare_filename is not None:
                        filename = bare_filename
                        body = bare_body
                    else:
                        # Strategy 7 (SIP-0118 S6): a labelled path comment just before the
                        # fence. Last, so nothing that resolves by the first six changes.
                        filename, last_used_heading_pos = _resolve_filename_from_labeled_line(
                            response, fence_start, last_used_heading_pos
                        )

    return filename, language, body, last_used_heading_pos


def _resolve_filename_from_labeled_line(
    response: str, fence_start: int, last_used_pos: int
) -> tuple[str | None, int]:
    """Strategy 7: ``(filename, line_end)`` when a labelled path comment
    (``-- path: x.luau``) sits within ``_HEADING_PROSE_DISTANCE_LINES`` lines before
    ``fence_start`` and after the last one used. Otherwise ``(None, last_used_pos)``."""
    window_start = max(last_used_pos + 1, max(0, fence_start - 500))
    window = response[window_start:fence_start]
    for match in reversed(list(_LABELED_PATH_LINE_RE.finditer(window))):
        if window[match.end() :].count("\n") <= _HEADING_PROSE_DISTANCE_LINES:
            logger.warning(
                "read %s's path from a comment before its fence, not inside it (SIP-0118 S6)",
                match.group("path"),
            )
            return match.group("path"), window_start + match.end()
    return None, last_used_pos


def _unfenced_files(response: str) -> list[dict]:
    """SIP-0118 S6's unfenced form: a response with no fence at all, whose files are separated by
    labelled path comments, each file being the lines up to the next. Read only when the response
    holds no fence, so a fenced response is never re-read this way. Text before the first label
    is prose and is left out; an unsafe path is left out, as a fenced one is."""
    labels = list(_LABELED_PATH_LINE_RE.finditer(response))
    files: list[dict] = []
    for i, label in enumerate(labels):
        end = labels[i + 1].start() if i + 1 < len(labels) else len(response)
        path = label.group("path")
        content = response[label.end() : end].lstrip("\n")
        if not _path_is_safe(path) or not content.strip():
            continue
        files.append(
            {
                "filename": path,
                "content": _as_file(content),
                "language": path.rsplit(".", 1)[-1].lower() if "." in path else "text",
            }
        )
    if files:
        logger.warning(
            "read %d file(s) from a response with no fences, by their path comments (SIP-0118 S6)",
            len(files),
        )
    return files


def cut_final_block(response: str) -> int | None:
    """Where the response's final fenced block opens, when that block has no close and #431's
    implicit close at EOF would take it; ``None`` otherwise.

    From the text alone the two cases are one: a model that dropped only its closing fence, and
    a generation the completion budget stopped mid-file. The caller tells them apart by the
    token count (#2149): under the cap, #431 recovers the file; at the cap, the block was cut,
    and this is where it starts, so it can be dropped rather than taken as written.
    """
    pos = 0
    while True:
        open_match = _OPEN_FENCE_RE.search(response, pos)
        if open_match is None:
            return None
        body_start = open_match.end() + 1
        close_match = _find_block_close(response, body_start)
        if close_match is not None:
            pos = close_match.end()
        elif _is_implicit_eof_close(response, body_start):
            return open_match.start()
        else:
            pos = body_start


def _is_deletion_token(token: str) -> bool:
    language, colon, _path = token.partition(":")
    return bool(colon) and language == DELETION_FENCE_LANGUAGE


@dataclass(frozen=True)
class FencedDeletions:
    """The deletion fences of a response (#2612): each path it removes, in emission order, and
    each fence that couldn't be read as one, as ``(path, reason, detail)``."""

    paths: tuple[str, ...] = ()
    malformed: tuple[tuple[str, str, str], ...] = ()

    @property
    def found(self) -> bool:
        return bool(self.paths or self.malformed)


def _fenced_blocks(response: str) -> Iterator[tuple[re.Match[str], str]]:
    """Each block of ``response`` as ``(open_match, body)``, closed or #431's implicit close at
    EOF. An opener with no close, and none safe to infer, is abandoned."""
    pos = 0
    while pos < len(response):
        open_match = _OPEN_FENCE_RE.search(response, pos)
        if not open_match:
            return
        body_start = open_match.end() + 1  # skip newline after header
        close_match = _find_block_close(response, body_start)
        if close_match:
            yield open_match, response[body_start : close_match.start()]
            pos = close_match.end()
        elif _is_implicit_eof_close(response, body_start):
            # #431: a single unterminated fence whose body runs cleanly to EOF: infer the dropped
            # close rather than losing the whole file.
            yield open_match, response[body_start:]
            pos = len(response)
        else:
            # No closing fence and inferring one is unsafe: abandon this opener.
            pos = body_start


def extract_fenced_deletions(response: str) -> FencedDeletions:
    """The deletion form's fences in ``response`` (#2612). A path named twice is one removal.

    A fence with anything but whitespace inside is malformed, never a removal: it reads as a file
    the model meant to write under the wrong language as much as a removal, and guessing either
    loses the other. So is an unsafe path (absolute, ``..``, a colon)."""
    if not response:
        return FencedDeletions()
    paths: list[str] = []
    malformed: list[tuple[str, str, str]] = []
    for open_match, body in _fenced_blocks(_strip_think_blocks(response)):
        token = open_match.group(1)
        if not _is_deletion_token(token):
            continue
        path = _strip_path_label(token.partition(":")[2])
        if not _path_is_safe(path):
            malformed.append(
                (path, MALFORMED_DELETION_UNSAFE_PATH, "an absolute path, `..` or a colon")
            )
        elif body.strip():
            malformed.append(
                (
                    path,
                    MALFORMED_DELETION_WITH_CONTENT,
                    f"the fence carries {len(body.strip())} characters; a removal carries none",
                )
            )
        elif path not in paths:
            paths.append(path)
    return FencedDeletions(tuple(paths), tuple(malformed))


def extract_fenced_files(
    response: str,
    expected_artifacts: list[str] | None = None,
    *,
    deletions_taken: bool = False,
) -> list[dict]:
    """Parse fenced code blocks into structured file records.

    Tries multiple resolution strategies per fence (see module docstring).
    Returns a list of ``{filename, content, language}`` dicts. Empty list
    if no resolvable, security-safe fences are found.

    Single-expected-artifact fallback (#566): when NO strategy resolves any
    file, the task expects exactly ONE artifact, and the response holds exactly
    ONE substantial filename-less fence, that fence is mapped to the expected
    path — a bare ``` ```python``` ``` emission with the whole file inside has
    exactly one place it can belong. Guarded to unambiguous cardinality only:
    it never fires when any fence resolved a filename (even an unsafe one),
    when two or more expected artifacts exist, or when the response holds two
    or more candidate fences.

    Security: rejects absolute paths, paths containing ``..`` segments,
    and paths containing ``:``.

    Args:
        response: Raw LLM response text.
        expected_artifacts: The task envelope's expected output paths, used
            only by the #566 fallback. ``None``/empty disables the fallback.
        deletions_taken: The caller reads the response's deletion fences itself
            (``extract_fenced_deletions``). Either way a deletion fence is never a
            file; a caller that doesn't take them has each one logged as refused.

    Returns:
        List of dicts with keys ``filename``, ``content``, ``language``.
    """
    if not response:
        return []

    # #130: strip Qwen3-family <think>...</think> reasoning blocks before
    # scanning for fences. Thinking-mode traces can contain stray ``` fences
    # (false matches) or consume the response budget entirely; stripping them
    # first is what PR #128's JSON extractor already does for impl handlers.
    response = _strip_think_blocks(response)

    if _OPEN_FENCE_RE.search(response) is None:
        # SIP-0118 S6: no fence at all, files separated by labelled path comments.
        unfenced = _unfenced_files(response)
        if unfenced:
            return _strip_placeholder_prefix(unfenced, expected_artifacts)

    results: list[dict] = []
    unlabeled: list[dict] = []  # #566 fallback candidates: no strategy resolved a name
    saw_labeled = False  # any fence that DID resolve a name (safe or not)
    last_used_heading_pos = -1

    for open_match, body in _fenced_blocks(response):
        if _is_deletion_token(open_match.group(1)):
            # #2612: a removal, never a file. Read as one it was an empty file at the path.
            saw_labeled = True
            if not deletions_taken:
                logger.warning(
                    "deletion form refused: %r names a removal, and this step takes none; the "
                    "file is neither removed nor emptied (#2612)",
                    open_match.group(1),
                )
            continue

        filename, language, body, last_used_heading_pos = _resolve_block(
            response, open_match.start(), open_match.group(1), body, last_used_heading_pos
        )

        if filename is None or not _path_is_safe(filename):
            if filename is None and body.strip():
                unlabeled.append({"content": body, "language": language or "text"})
            else:
                saw_labeled = True
            continue

        saw_labeled = True
        results.append(
            {
                "filename": filename,
                "content": _as_file(body),
                "language": language or "text",
            }
        )

    if not results:
        fallback = _single_expected_artifact_fallback(unlabeled, expected_artifacts, saw_labeled)
        if fallback is not None:
            return [fallback]

    return _strip_placeholder_prefix(results, expected_artifacts)


#: The literal segment the fence-format examples used to open with (``path/to/file``). A
#: model that copies the example writes a real file under a directory nothing expects.
_PLACEHOLDER_PREFIX = "path/"


def _strip_placeholder_prefix(
    records: list[dict], expected_artifacts: list[str] | None
) -> list[dict]:
    """Drop a leading ``path/`` the expected list does not ask for, and say so (#1272).

    React roll 5: the qa role copied the fence-format example's ``path/to/file`` literally
    and emitted a correct suite at ``path/backend/tests/test_runs.py``. Nothing expected
    that path, so every criterion naming the real one failed ``file_not_found`` and a whole
    round was spent on a suite that was already right.

    A backstop, not the fix — the examples now name the task's own expected file. It fires
    only when the prefix cannot be what the task asked for: an expected artifact genuinely
    under ``path/`` keeps it, and a task expecting nothing in particular is left alone,
    because then there is nothing to say the prefix is wrong.
    """
    expected = set(expected_artifacts or ())
    if not expected:
        return records
    for record in records:
        name = str(record.get("filename") or "")
        if not name.startswith(_PLACEHOLDER_PREFIX) or name in expected:
            continue
        stripped = name[len(_PLACEHOLDER_PREFIX) :]
        if stripped not in expected:
            continue
        logger.warning(
            "fence path placeholder: %r emitted under the example's literal %r segment; "
            "stripped to %r, which the task expects (#1272)",
            name,
            _PLACEHOLDER_PREFIX,
            stripped,
        )
        record["filename"] = stripped
    return records


def _single_expected_artifact_fallback(
    unlabeled: list[dict],
    expected_artifacts: list[str] | None,
    saw_labeled: bool,
) -> dict | None:
    """#566: map the sole filename-less fence to the sole expected artifact.

    Fires only when every cardinality is exactly one and nothing labeled was
    seen anywhere in the response — any resolved filename (even a rejected
    unsafe one) means the model IS labeling its fences and a missing label is
    ambiguity, not convention drift. Returns the mapped record or ``None``.
    """
    if saw_labeled or len(unlabeled) != 1:
        return None
    expected = [e for e in (expected_artifacts or []) if isinstance(e, str) and e]
    if len(expected) != 1 or not _path_is_safe(expected[0]):
        return None
    candidate = unlabeled[0]
    return {
        "filename": expected[0],
        "content": _as_file(candidate["content"]),
        "language": candidate["language"],
    }
