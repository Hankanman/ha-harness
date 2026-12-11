"""Check that a bumped ``pyproject.toml`` changed nothing but version numbers.

The bump and release workflows run installed packages in a job that cannot
write, then hand its ``pyproject.toml`` to one that commits it, and what is
committed is what gets built and published. This runs in the second job, from
the repository's own copy, so that what the handoff may change is exactly what
``scripts/bump.py`` and ``scripts/release.py`` change: the project version and
the version of a dependency pin (or its removal), and nothing else, such as
the build backend or hatch's configuration.

Usage: ``python3 scripts/check_bump.py OLD NEW`` (two ``pyproject.toml`` paths).
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

#: ``version = "2026.12.1"``, the project's own version.
VERSION_LINE = re.compile(r'^version = "\d{4}\.\d{1,2}\.\d+"$')

#: A whole dependency line, with or without its pin: ``  "gTTS==2.5.4",``.
PIN_LINE = re.compile(
    r'^(?P<indent>\s+)"(?P<name>[A-Za-z0-9_.-]+)(?:==[0-9A-Za-z.!+_-]+)?",?$'
)


def _shape(line: str) -> str | None:
    """A line with the part a bump may change taken out.

    Args:
        line: One line of ``pyproject.toml``.

    Returns:
        The line as a bump leaves it unchanged, or ``None`` if a bump never
        touches a line like it.
    """
    if VERSION_LINE.match(line):
        return "version"
    if match := PIN_LINE.match(line):
        return f"pin {match['name'].lower()}"
    return None


def problems(old: str, new: str) -> list[str]:
    """What differs between two ``pyproject.toml`` texts beyond a bump.

    Args:
        old: The committed text.
        new: The text handed over.

    Returns:
        One message per line a bump would not have changed; empty if clean.
    """
    old_lines, new_lines = old.splitlines(), new.splitlines()
    if len(old_lines) != len(new_lines):
        return [f"line count changed: {len(old_lines)} -> {len(new_lines)}"]
    found = []
    for number, (before, after) in enumerate(
        zip(old_lines, new_lines, strict=True), start=1
    ):
        if before == after:
            continue
        shape = _shape(before)
        if shape is None or shape != _shape(after):
            found.append(f"line {number}: {before!r} -> {after!r}")
    return found


def main(argv: list[str]) -> int:
    """Compare two files and say what a bump would not have changed.

    Returns:
        0 if the new text is a plain bump of the old, else 1.
    """
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    old, new = (Path(path).read_text(encoding="utf-8") for path in argv[1:])
    if found := problems(old, new):
        print("pyproject.toml changed beyond a bump:", file=sys.stderr)
        for message in found:
            print(f"  {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
