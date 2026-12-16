"""The repository is public: no real names, hosts or addresses may creep into any file."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "dist",
}

FORBIDDEN = [
    "høj" + "gaard",
    "hoj" + "gaard",
    "jos" + "va",
    "al" + "va ",
    "le" + "vi ",
    "mkf" + ".m.skoleintra",
    "deh" + "oej",
    "rm" + ".dk",
]


def _files() -> list[Path]:
    return [
        path
        for path in ROOT.rglob("*")
        if path.is_file() and not EXCLUDED_DIRS.intersection(path.relative_to(ROOT).parts)
    ]


def test_repository_has_files_to_scan() -> None:
    assert any(path.suffix == ".py" for path in _files())


@pytest.mark.parametrize("needle", FORBIDDEN)
def test_no_private_strings_in_repository(needle: str) -> None:
    offenders = []
    for path in _files():
        try:
            text = path.read_bytes().decode("utf-8", errors="ignore").lower()
        except OSError:
            continue
        if needle in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"{needle!r} found in {offenders}"
