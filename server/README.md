# Haven server

The local Python service behind Haven: FastAPI on `127.0.0.1`, SQLite vault, llama.cpp models.

```sh
uv run haven serve            # random free port, random token
uv run haven serve --port 8765 --token dev --vault /tmp/haven-dev
uv run pytest -q
```

See `../docs/architecture.md` (the contract) and `../docs/architecture.md` (who owns what).
