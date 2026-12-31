"""Run OpenMed token classifiers on Apple silicon with MLX. Imported only when a model loads.

We read the tokenizer with the ``tokenizers`` library and build the network with
``openmed.mlx.models.load_model``. That path never touches the network: no Hugging Face
lookups and no ``transformers`` import (verified by test_offline in tests/specialists).

All MLX work of every add-on happens on one shared thread (MLX streams belong to the thread
that made them), serialised, so callers in the event loop just await ``run``.
"""

from __future__ import annotations

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from medika.specialists.spans import Span, Token, chunks, group_tokens

MAX_TOKENS = 512


class TokenClassifier:
    """One BIO token-classification model in an MLX artifact folder."""

    def __init__(self, model_dir: Path) -> None:
        import mlx.core as mx  # noqa: F401  (fail early if MLX is missing)
        from openmed.mlx.models import load_model
        from tokenizers import Tokenizer

        self.dir = Path(model_dir)
        cfg = json.loads((self.dir / "config.json").read_text())
        self.id2label = {int(k): v for k, v in cfg["id2label"].items()}
        self.tokenizer = Tokenizer.from_file(str(self.dir / "tokenizer.json"))
        self.tokenizer.no_truncation()  # we split long pieces ourselves; nothing is dropped
        self.tokenizer.no_padding()
        self.model = load_model(self.dir)

    def tag(self, text: str) -> list[Span]:
        """Spans with model types ("DISEASE", "CHEM", "first_name", ...), offsets into text."""
        import mlx.core as mx

        out: list[Span] = []
        pieces = list(chunks(text))
        while pieces:
            offset, piece = pieces.pop(0)
            if not piece.strip():
                continue
            enc = self.tokenizer.encode(piece)
            if len(enc.ids) > MAX_TOKENS:
                # number-dense text (lab tables, ID blocks) can pass 512 tokens in 1,200
                # characters: split it again rather than let the encoder drop the tail
                half = max(50, len(piece) // 2)
                pieces[:0] = [(offset + o, p) for o, p in chunks(piece, max_chars=half)]
                continue
            ids = mx.array([enc.ids])
            mask = mx.array([enc.attention_mask], dtype=mx.float32)
            logits = self.model(ids, attention_mask=mask)
            probs = mx.softmax(logits, axis=-1)[0]
            pred = mx.argmax(probs, axis=-1)
            mx.eval(pred, probs)
            pred_l = pred.tolist()
            probs_l = probs.tolist()
            toks = []
            for i, (lab_id, (s, e)) in enumerate(zip(pred_l, enc.offsets)):
                label = self.id2label.get(lab_id, "O")
                if label == "O" or e <= s:
                    continue
                toks.append(Token(i, label, s, e, probs_l[i][lab_id]))
            for sp in group_tokens(piece, toks):
                out.append(Span(sp.start + offset, sp.end + offset, sp.type, sp.score))
        return out


_POOL: ThreadPoolExecutor | None = None


def _pool() -> ThreadPoolExecutor:
    """One thread for all MLX work of every add-on: MLX streams belong to a thread, and the
    add-ons never run two models on the GPU at once."""
    global _POOL
    if _POOL is None:
        _POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="medika-specialist")
    return _POOL


class ModelHost:
    """Loads named models lazily on the shared MLX thread and drops them after idle time."""

    def __init__(self, dirs: dict[str, Path], idle_seconds: float = 600.0) -> None:
        self._dirs = dirs
        self._models: dict[str, Any] = {}
        self._pool = _pool()
        self._idle = idle_seconds
        self._last_used = 0.0
        self._timer: asyncio.TimerHandle | None = None
        self.load_seconds: float | None = None

    def _ensure(self) -> dict[str, Any]:
        if not self._models:
            t0 = time.perf_counter()
            self._models = {name: TokenClassifier(d) for name, d in self._dirs.items()}
            self.load_seconds = time.perf_counter() - t0
        return self._models

    def _unload(self) -> None:
        self._models = {}
        try:
            import mlx.core as mx

            mx.clear_cache()
        except Exception:  # noqa: BLE001 - freeing memory is best effort
            pass

    async def call(self, fn, *args):
        """Run ``fn(models, *args)`` on the worker thread."""
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(self._pool, lambda: fn(self._ensure(), *args))
        self._last_used = time.monotonic()
        if self._timer:
            self._timer.cancel()
        self._timer = loop.call_later(self._idle, self._maybe_unload, loop)
        return result

    def _maybe_unload(self, loop: asyncio.AbstractEventLoop) -> None:
        if time.monotonic() - self._last_used >= self._idle - 1:
            loop.run_in_executor(self._pool, self._unload)

    @property
    def loaded(self) -> bool:
        return bool(self._models)

    async def aclose(self) -> None:
        if self._timer:
            self._timer.cancel()
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._pool, self._unload)
