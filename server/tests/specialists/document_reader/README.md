# Document reader measurement (2026-12-08)

Not part of the pytest suite. Reproduces docs/specialists.md §8.

1. `python make_docs.py OUTDIR`: renders the nine synthetic documents and `truth.json` (Pillow only).
2. `<installed venv python> -I harness.py RUN MODEL` with MODEL `none`, `qwen` or `medgemma-q8`:
   starts one llama-server (same flags as runtime), runs the real import queue (OCR, layout
   readers, then `importers/clerk.py`) in a temporary MEDIKA_HOME, then asks the same model the
   same schema with the picture instead of the OCR text. `APP` points at a frozen copy of
   `server/medika`; `docs/` is expected next to the script.
3. `python score.py -v`: the tables.
