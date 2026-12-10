"""Live the generated history through Home Assistant once the instance exists."""

from __future__ import annotations

from typing import TYPE_CHECKING

from . import BuildContext, Plugin

if TYPE_CHECKING:
    from ..instance import Instance


class Backfill(Plugin):
    """Backfill a new instance's days (``harness.backfill``)."""

    name = "backfill"
    title = "Backfill"
    part = True
    requires = ()

    def after_create(self, instance: Instance, context: BuildContext) -> None:
        """Boot the instance on a fast clock and live the days into it."""
        if not (context.backfill and context.days > 0):
            return
        from .. import backfill  # noqa: PLC0415 - it imports the instance

        backfill.run(
            instance.path,
            days=context.days,
            seed=str(context.seed),
            until=context.until,
        )


plugin = Backfill()
