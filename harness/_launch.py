"""Home Assistant entry point used to start a harness instance.

Invoked as ``python -m harness._launch <config_dir> [args...]``.

It exists for one reason: the integrations an instance runs must come from
the instance's own ``custom_components``, and nothing else on ``sys.path``.

An editable install of an integration's repo puts a custom path hook on
``sys.path`` (``__editable__.<project>...``) whose finder file can go missing
when the venv is rebuilt, and Home Assistant's component importer then dies
on a ``FileNotFoundError`` that has nothing to do with the code under test.
Its meta-path finder also maps the integration package straight to the
checkout, whatever ``sys.path`` says. Both are dropped: a no-op on a healthy
install, and a confusing debugging detour saved on a broken one.

Any ``sys.path`` entry holding a ``custom_components`` directory goes too
(an integration's checkout, which ``python -m`` and ``PYTHONPATH`` put
there). Home Assistant imports the ``custom_components`` namespace package
with the config directory mounted, then unmounts it -- and a namespace
package's search path is recomputed from ``sys.path``, so from then on only
the checkout's copy would be visible. When the instance links that same
checkout it is the same code, but an instance running a release would
silently run the checkout instead.
"""

from __future__ import annotations

from pathlib import Path
import sys


def _has_custom_components(entry: str) -> bool:
    """Whether a ``sys.path`` entry holds a ``custom_components`` directory.

    Args:
        entry: A ``sys.path`` entry; empty means the working directory.

    Returns:
        True if it does.
    """
    return (Path(entry or ".") / "custom_components").is_dir()


def main() -> int:
    """Start Home Assistant against the config directory in ``argv[1]``.

    Returns:
        Home Assistant's exit code.
    """
    config_dir = sys.argv[1]
    extra = sys.argv[2:]
    sys.path = [
        entry
        for entry in sys.path
        if "__editable__" not in entry and not _has_custom_components(entry)
    ]
    sys.meta_path = [
        finder
        for finder in sys.meta_path
        if not getattr(finder, "__module__", "").startswith("__editable__")
    ]

    # Imported after the path fix-up, which is the entire reason this
    # launcher exists.
    from homeassistant.__main__ import main as hass_main  # noqa: PLC0415

    sys.argv = ["hass", "--config", config_dir, "--skip-pip", *extra]
    return hass_main()


if __name__ == "__main__":
    sys.exit(main())
