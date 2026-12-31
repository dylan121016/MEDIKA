"""One module per record source, plus the queue that runs them. Owner: importers.

``build_import_queue(vault, models, specialists)`` is the factory ``app.py`` calls. It is
cheap: no event loop, thread, model or file work happens until ``start()``.
"""

from __future__ import annotations

from medika.contracts import ModelManager, Specialist, Vault


def build_import_queue(vault: Vault, models: ModelManager | None, specialists: list[Specialist] | None):
    from medika.importers.queue import ImportQueueImpl

    return ImportQueueImpl(vault, models, specialists)


__all__ = ["build_import_queue"]
