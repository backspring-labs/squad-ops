"""No shell script and no operations page gives a secret to a program as an argument (#3770).

What bug would this catch? A password that every account on the box can read. ``ps`` shows a running
program's arguments to all of them, a container's programs included. Each deploy did this with the
sign-in server's database password, and with it an account can give itself any role.

A secret goes in on the program's input (``val NAME | program``, ``-d @-``, ``--password-from-stdin``) or in
its environment (``NAME="$SECRET" program``, ``docker exec -e NAME``).

It reads shell, and knows a secret by its name. So it can't see one under another name (``$1``, ``${!name}``),
one that a Python program gives to the program it starts, or what an image's own start does.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PAGES = sorted((ROOT / "docs/ops").rglob("*.md"))
SCRIPTS = sorted(
    p
    for folder in ("scripts", "infra", "tests")
    for p in (ROOT / folder).rglob("*")
    if p.suffix == ".sh"
    or (not p.suffix and p.is_file() and re.match(rb"#!.*\b(ba|z)?sh\b", p.read_bytes()[:40]))
)

#: A name that says it holds a secret, or an address with one in it. ``PASSWORD_VAR`` holds a name,
#: ``TOKEN_FILE`` a path, and ``have_password`` a 0 or a 1.
_SECRET = (
    r"(?!have_)\w*(?:PASSWORD|PASSWD|_PASS\b|\bpw\b|SECRET|TOKEN(?!S)|API_?KEY|SALT|DSN"
    r"|(?:DATABASE|POSTGRES|REDIS|RABBITMQ|AMQP)_URL)(?!\w*_(?:VAR|FILE|PATH|NAME|URL)\b)\w*"
)
#: Its value: ``$NAME``, ``${NAME}``, or a command that reads it, as the rotation page's ``val`` does.
_VALUE = re.compile(rf"\$\{{?{_SECRET}|\$\([^)]*(?<![$\w{{]){_SECRET}", re.IGNORECASE)
_LEADS_IN = {"if", "elif", "while", "until", "!", "then", "else", "do", "{", "time"}
#: What starts no program: the shell's own words, the scripts' functions that print, and
#: ``sed_in_place``, which gives sed its expression on the input.
_NO_PROGRAM = set(
    "printf echo export local readonly return read test [ [[ : say die info warn error success "
    "sed_in_place".split()
)


def _substituted(line: str) -> tuple[str, list[str]]:
    """``line`` with a mark for each ``$(...)``, and the commands the marks stand for. The shell reads those
    apart, whatever quotes and spaces they hold."""
    inner: list[str] = []
    while (start := line.find("$(")) >= 0:
        depth = 1
        for end in range(start + 2, len(line)):
            depth += {"(": 1, ")": -1}.get(line[end], 0)
            if not depth:
                break
        else:  # it closes on a later line
            break
        inner.append(line[start + 2 : end])
        line = f"{line[:start]}\0{len(inner) - 1}\0{line[end + 1 :]}"
    return line, inner


def _commands(line: str) -> Iterator[tuple[str, list[str]]]:
    """Each command of ``line``, with what stands before it: nothing, or ``|``, ``&&``, ``(``."""
    line, inner = _substituted(line)
    for text in inner:
        yield from _commands(text)
    lexer = shlex.shlex(line, posix=True, punctuation_chars="|&;()")
    lexer.whitespace_split, lexer.commenters = True, ""
    before, command = "", []
    for word in lexer:
        if set(word) <= set("|&;()"):
            yield before, command
            before, command = word, []
        else:
            command.append(re.sub(r"\0(\d+)\0", lambda m: f"$({inner[int(m[1])]})", word))
    yield before, command


def secrets_given_as_arguments(text: str) -> list[str]:
    """Each command of ``text`` that starts a program with a secret among its arguments, and each list of
    options kept for one (``args+=(-e "NAME=$NAME")``)."""
    found = []
    text = re.sub(r"\\\n\s*", " ", re.sub(r"`([^`\n]*)`", r"$(\1)", text))
    for line in text.splitlines():
        if line.lstrip().startswith("#") or not _VALUE.search(line):
            continue
        for before, words in _commands(line):
            while words and (words[0] in _LEADS_IN or re.match(r"\w+\+?=", words[0])):
                words = words[1:]
            if not words or words[0] in _NO_PROGRAM:
                continue
            if words[0].startswith("-"):
                if before not in ("", "("):  # a condition's next part: [[ -z "$A" || -z "$B" ]]
                    continue
                words = ["", *words]
            given = [w for ahead, w in zip(words, words[1:], strict=False) if ahead != "<<<"]
            if any(_VALUE.search(w) for w in given):
                found.append(" ".join(words).strip())
    return found


def _shell(path: Path) -> str:
    """A script whole. A page's commands: its shell blocks, those with no language named, and what stands
    in backticks."""
    if path.suffix != ".md":
        return path.read_text()
    lines, block = [], None
    for line in path.read_text().splitlines():
        if fence := re.match(r"\s*```(\w*)", line):
            block = fence[1] if block is None else None
        elif block is None:
            lines += re.findall(r"`([^`]+)`", line)
        elif block in ("", "bash", "sh", "shell"):
            lines.append(line)
    return "\n".join(lines)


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
        'args+=(-e "${name}=${password}")',
        '    -e "POSTGRES_PASSWORD=$POSTGRES_PASSWORD"',
        'psql "$DATABASE_URL" -c "select 1"',
        'mongo -p "$DB_PASS"',
        'program --key "${api_key}"',
        'program --password "$(from_env_or_dotenv POSTGRES_PASSWORD)"',
        "program --password `cat secrets/db_password.txt`",
        'program --password "$(<secrets/db_password.txt)"',
        "docker exec -e TOKEN=$(grep ^SERVICE_TOKEN= .env | cut -d= -f2-) box program",
        'program --password "$(val "POSTGRES_PASSWORD" "$OLD")"',
    ],
)
def test_each_way_it_was_done_is_found(command):
    """Bug caught: a guard that reads past one of them. The first five shipped, and the first release of
    #3770 wrote the ninth."""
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
        'if [[ -n "$HOST" &&  -n "$TOKEN" && -n "$PORT" ]]; then',
        'say "$have_keycloak_password"',
        'psql -v have_test_password="$have_test_password"',
        'keycloak_realm_sync.py --password-file "$REPO/secrets/keycloak_admin_password.txt"',
        'curl -s "$TOKEN_URL"',
    ],
)
def test_a_secret_the_shell_keeps_or_pipes_is_allowed(command):
    assert secrets_given_as_arguments(command) == []
