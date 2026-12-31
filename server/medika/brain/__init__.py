"""Safety, context, chat, tools, briefs. Owner: brain. See README.md.

``build_brain(vault, models, specialists)`` is called by ``app.py`` at startup. It is cheap:
no model is loaded and no file is read until the first question.
"""

from __future__ import annotations

from collections.abc import Sequence

from medika.contracts import ModelManager, Specialist, Vault


def build_brain(vault: Vault, models: ModelManager | None, specialists: Sequence[Specialist] = ()):
    from medika.brain.service import MEDIKABrain

    return MEDIKABrain(vault, models, specialists)
