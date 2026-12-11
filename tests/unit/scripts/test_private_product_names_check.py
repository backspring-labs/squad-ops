"""The check that counts a private product's own names in this repository (#3552).

What bugs would these catch? A name printed in the report; a name this repository's own files
carry (a README, a Main) counted as the product's; a name found inside a longer word; the names
written where one ``git add`` makes them public; and a product that can't be read answered as a
product with no names here. Every name is invented.
"""

from __future__ import annotations

import importlib.util
import json
import stat
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "private_product_names_check.py"
_spec = importlib.util.spec_from_file_location("private_product_names_check", _SCRIPT)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

MODULE = "QuillfeatherLedger"
INSTANCE = "TX_Marrowgate"
PRODUCT_PATH = "src/Client/Views/QuillfeatherLedger.luau"


def _repository(root: Path, files: dict[str, str]) -> Path:
    root.mkdir(parents=True)
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    for command in (
        ["init", "-q"],
        ["add", "-A"],
        ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x"],
    ):
        subprocess.run(["git", "-C", str(root), *command], check=True)
    return root


@pytest.fixture
def product(tmp_path):
    return _repository(
        tmp_path / "product",
        {
            PRODUCT_PATH: "return {}\n",
            "README.md": "the product\n",
            "src/Main.client.luau": "\n",
            "src/Orb.luau": "\n",
        },
    )


@pytest.fixture
def public(tmp_path):
    return _repository(
        tmp_path / "public",
        {
            "README.md": "QuillfeatherLedgers is a longer word, and README is this repository's.\n",
            "adapters/reader.py": f'"""Script \'Client.Views.{MODULE}\', Line 3 ({MODULE})."""\n',
            "docs/record.md": f"The squad wrote `{PRODUCT_PATH}` and read `{INSTANCE}`.\n",
            "src/Main.py": "Main = 1\n",
            "docs/short.md": "An Orb is a word. `Orb.luau` is the product's file.\n",
        },
    )


def _run(capsys, *args: str) -> tuple[int, dict]:
    code = check.main(list(args))
    out = capsys.readouterr().out
    return code, (json.loads(out) if out else {})


def test_names_are_counted_by_file_and_never_printed(product, public, tmp_path, capsys):
    names = tmp_path / "names.txt"
    names.write_text(f"{INSTANCE}\n", encoding="utf-8")

    code, report = _run(
        capsys, "--product", str(product), "--repo", str(public), "--names", str(names)
    )

    assert code == 1
    assert report["names_found"] == 4  # the stem, the path, the instance, the short file's name
    assert report["files"] == [
        {"path": "adapters/reader.py", "names": 1, "occurrences": 2},
        {"path": "docs/record.md", "names": 2, "occurrences": 2},
        {"path": "docs/short.md", "names": 1, "occurrences": 1},
    ]
    assert MODULE not in json.dumps(report) and INSTANCE not in json.dumps(report)


def test_a_name_this_repository_carries_or_a_longer_word_isnt_the_products(product, public, capsys):
    """README and Main are both repositories', and ``QuillfeatherLedgers`` isn't the module."""
    _code, report = _run(capsys, "--product", str(product), "--repo", str(public))

    assert [row["path"] for row in report["files"]] == [
        "adapters/reader.py",
        "docs/record.md",
        "docs/short.md",
    ]


def test_an_ignored_name_and_a_short_one_are_left_out(product, public, tmp_path, capsys):
    ignore = tmp_path / "ignore.txt"
    ignore.write_text(f"{MODULE}\n{PRODUCT_PATH}\n", encoding="utf-8")

    code, report = _run(
        capsys,
        "--product", str(product), "--repo", str(public), "--ignore", str(ignore),
        "--min-length", "50",
    )  # fmt: skip

    assert (code, report["names_found"], report["files"]) == (0, 0, [])


def test_the_names_found_go_to_a_private_file_outside_the_repository(
    product, public, tmp_path, capsys
):
    out = tmp_path / "found.txt"

    _run(capsys, "--product", str(product), "--repo", str(public), "--names-to", str(out))

    assert out.read_text(encoding="utf-8").splitlines() == [
        f"2\t{MODULE}",
        f"1\t{PRODUCT_PATH}",
        "1\tOrb.luau",
    ]
    assert stat.S_IMODE(out.stat().st_mode) == 0o600


def test_names_written_inside_the_repository_are_refused(product, public, capsys):
    inside = public / "found.txt"

    code = check.main(["--product", str(product), "--repo", str(public), "--names-to", str(inside)])

    assert code == 2
    assert not inside.exists()
    assert "outside the repository" in capsys.readouterr().err


def test_a_product_that_cant_be_read_isnt_a_product_with_no_names_here(public, tmp_path, capsys):
    code = check.main(["--product", str(tmp_path / "absent"), "--repo", str(public)])

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "isn't a git repository" in captured.err
