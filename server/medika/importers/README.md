# medika/importers

**Owner:** importers builder. Also owns `fixtures/` (synthetic records only) and `api/imports.py`.

**Scope:** one module per source in design §8 (Apple Health, FHIR, C-CDA, PDF, images,
DICOM, text), the background job queue, and the suggestion of which member a file belongs to.

**Implements:** `contracts.Importer` (one per source) and `contracts.ImportQueue`.
Expose `build_import_queue(vault, models, specialists) -> ImportQueue` from
`medika/importers/__init__.py`; `app.py` calls it at startup (cheap; no work at construction).

**Consumes:** `Vault` (only way to write), `ModelManager.ensure_loaded("clerk")` through
`ImportContext.clerk`, `Specialist` for tagging, `medika.events.EventHub` for `events()`.

Every record gets a `dedupe_key`; every importer is safe to run twice. Bulk writes go
through `Vault.upsert_records` inside `asyncio.to_thread`. Dependencies go in the
`importers` optional group of `server/pyproject.toml` (ask the lead to add them).
