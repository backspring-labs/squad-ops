"""No shell script and no operations page gives a secret to a program as an argument (#3770).

What bug would this catch? A password that every account on the box can read. ``ps`` shows a running
program's arguments to all of them, a container's programs included. Each deploy did this with the
sign-in server's database password, and with it an account can give itself any role.

A secret goes in on the program's input (``val NAME | program``, ``-d @-``, ``--password-from-stdin``) or in
its environment (``NAME="$SECRET" program``, ``docker exec -e NAME``).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAGES = sorted((ROOT / "docs/ops").rglob("*.md"))
SCRIPTS = sorted(p for folder in ("scripts", "infra") for p in (ROOT / folder).rglob("*.sh"))

#: A name that says it holds a secret. ``PASSWORD_VAR`` holds a name, ``TOKEN_FILE`` a path, and
#: ``have_password`` a 0 or a 1.
_SECRET = (
    r"\w*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_KEY|SALT|password|secret|token)"
    r"(?!\w*_(?:VAR|FILE|PATH|NAME|URL)\b)\w*"
)
#: Its value: ``$NAME``, ``${NAME}``, or a command that reads it, as the rotation page's ``val`` does.
_VALUE = re.compile(rf"\$\{{?(?!have_){_SECRET}|\$\((?:val|grep|cat|sed|awk)\b[^)]*{_SECRET}")
_LEADS_IN = {"if", "elif", "while", "until", "!", "then", "else", "do", "{", "time"}
#: What starts no program: the shell's own words, the scripts' functions that print, and
#: ``sed_in_place``, which gives sed its expression on the input.
_NO_PROGRAM = set(
    "printf echo export local readonly return read test [ [[ : say die info warn error success "
    "sed_in_place".split()
)


def _inner(word: str) -> Iterator[str]:
    """The commands substituted into ``word``, without their ``$(`` and ``)``."""
    for start in (m.end() for m in re.finditer(r"\$\(", word)):
        depth = 1
        for end in range(start, len(word)):
            depth += {"(": 1, ")": -1}.get(word[end], 0)
            if not depth:
                yield word[start:end]
                break


def _commands(line: str) -> Iterator[list[str]]:
    lexer = shlex.shlex(line, posix=True, punctuation_chars="|&;()")
    lexer.whitespace_split, lexer.commenters = True, ""
    command: list[str] = []
    for word in lexer:
        for inner in _inner(word):
            yield from _commands(inner)
        if set(word) <= set("|&;()"):
            yield command
            command = []
        else:
            command.append(word)
    yield command


def secrets_given_as_arguments(text: str) -> list[str]:
    """Each command of ``text`` that starts a program with a secret among its arguments."""
    found = []
    for line in re.sub(r"\\\n\s*", " ", text).splitlines():
        if line.lstrip().startswith("#") or not _VALUE.search(line):
            continue
        for words in _commands(line):
            while words and (words[0] in _LEADS_IN or re.match(r"\w+\+?=", words[0])):
                words = words[1:]
            if not words or words[0] in _NO_PROGRAM or words[0].startswith("-"):
                continue
            given = [w for before, w in zip(words, words[1:], strict=False) if before != "<<<"]
            if any(_VALUE.search(w) for w in given):
                found.append(" ".join(words))
    return found


def _shell(path: Path) -> str:
    text = path.read_text()
    if path.suffix != ".md":
        return text
    blocks = re.findall(r"^```(?:bash|sh|shell)\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
    return "\n".join(blocks)


@pytest.mark.parametrize("path", [*SCRIPTS, *PAGES], ids=lambda p: str(p.relative_to(ROOT)))
def test_a_secret_is_never_an_argument(path):
    assert secrets_given_as_arguments(_shell(path)) == []


@pytest.mark.parametrize(
    "command",
    [
        'docker exec -i -e "${PASSWORD_VAR}=${password}" "$CONTAINER" bash -s < "$INIT_SCRIPT"',
        'psql -U squadops -v test_password="${POSTGRES_TEST_PASSWORD:-}"',
        'elif KEEP=1 uploader.py --host "$HOST" \\\n    --secret-key "$LF_SECRET"; then',
        'printf x | docker exec -i box psql -U squadops -v pw="$(val POSTGRES_PASSWORD)"',
        'docker exec box rabbitmqctl change_password squadops "$(val RABBITMQ_PASSWORD)"',
        'sed -i "s|^KEY=.*|KEY=${LANGFUSE_SECRET_KEY}|" .env',
        'answer=$(curl -s -d "{\\"name\\":\\"x\\",\\"password\\":\\"${LANGFUSE_PASSWORD}\\"}" "$URL")',
        'answer="$(curl -s -H "Authorization: Bearer $TOKEN" "$URL")"',
    ],
)
def test_each_way_it_was_done_is_found(command):
    """Bug caught: a guard that reads past one of them. The first five shipped."""
    assert len(secrets_given_as_arguments(command)) == 1


@pytest.mark.parametrize(
    "command",
    [
        'export "${PASSWORD_VAR}=${password}"',
        'names+=(-e "$PASSWORD_VAR")',
        'LANGFUSE_SECRET_KEY="$LF_SECRET" python uploader.py --host "$HOST"',
        'NEW="$(val POSTGRES_PASSWORD)" docker exec -i -e NEW box psql -U squadops',
        "val RABBITMQ_PASSWORD | docker exec -i box rabbitmqctl change_password squadops",
        'printf "password=%s" "$LANGFUSE_PASSWORD" | curl -s -d @- "$URL"',
        'if [[ -z "$PUBLIC" || -z "$LANGFUSE_SECRET_KEY" ]]; then',
        'program <<< "$PASSWORD"',
    ],
)
def test_a_secret_the_shell_keeps_or_pipes_is_allowed(command):
    assert secrets_given_as_arguments(command) == []
