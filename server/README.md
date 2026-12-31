# MEDIKA server

The local Python service behind MEDIKA: FastAPI on `127.0.0.1`, SQLite vault, llama.cpp models.

```sh
uv run medika serve            # random free port, random token
uv run medika serve --port 8765 --token dev --vault /tmp/medika-dev
uv run pytest -q
```

See `../docs/architecture.md` (the contract) and `../docs/architecture.md` (who owns what).
