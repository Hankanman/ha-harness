"""Number the next release of the harness and write it into ``pyproject.toml``.

Releases are ``YEAR.MONTH.PATCH``, on the harness's own schedule: the month
the release is made in, and a patch that counts that month's releases from 0.
The number says nothing about Home Assistant; the pins do.

Prints the new version. Takes the existing tags from ``git``. Standard library
only, so CI can run it before anything is installed.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime
from pathlib import Path
import re
import subprocess
import sys

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def next_version(tags: Iterable[str], today: date) -> str:
    """The version the next release takes.

    Args:
        tags: Every existing tag.
        today: The day of the release.

    Returns:
        This month's next patch number.
    """
    prefix = f"{today.year}.{today.month}."
    patches = [
        int(tag.removeprefix(prefix))
        for tag in tags
        if re.fullmatch(re.escape(prefix) + r"\d+", tag)
    ]
    return f"{prefix}{max(patches, default=-1) + 1}"


def with_version(text: str, version: str) -> str:
    """``pyproject.toml`` text with the project's version set."""
    return re.sub(
        r'^version = "[^"]+"',
        f'version = "{version}"',
        text,
        count=1,
        flags=re.MULTILINE,
    )


def main() -> int:
    """Set the next release's version."""
    tags = subprocess.run(
        ["git", "tag", "--list"], check=True, capture_output=True, text=True
    ).stdout.split()
    version = next_version(tags, datetime.now(UTC).date())
    text = PYPROJECT.read_text(encoding="utf-8")
    PYPROJECT.write_text(with_version(text, version), encoding="utf-8")
    print(version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
