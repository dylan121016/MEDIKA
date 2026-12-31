"""Model download and llama-server management. Owner: runtime. See README.md."""

from __future__ import annotations

from pathlib import Path

from medika.contracts import Vault


def build_model_manager(home: Path, vault: Vault | None):
    """The app's ModelManager. Cheap: no network, no processes, no tasks until first use."""
    from medika.runtime.manager import LlamaModelManager

    return LlamaModelManager(home, vault)
