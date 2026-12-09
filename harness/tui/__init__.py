"""The terminal UI (``harness tui``): a dashboard for instances.

``model`` and ``operations`` are plain Python and tested without a terminal;
``app`` and ``screens`` are the Textual front end over them.
"""

from __future__ import annotations

from pathlib import Path


def run(root: Path | None = None) -> int:
    """Run the terminal UI until it is quit.

    Args:
        root: The directory instances live in; ``instances`` here by default.

    Returns:
        Process exit code.
    """
    from .app import HarnessApp  # noqa: PLC0415 - Textual is slow to import

    HarnessApp(root).run()
    return 0
