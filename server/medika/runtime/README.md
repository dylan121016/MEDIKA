# medika/runtime

**Owner:** runtime builder. Also owns `install.sh`, `uninstall.sh`, `api/models.py`.
Decisions: design §12 D67–D75. Measurements: `docs/architecture.md` (Runtime, Downloads,
Installer).

| Module | What it does |
|---|---|
| `__init__.py` | `build_model_manager(home, vault)`: cheap, no processes until first use |
| `manager.py` | `LlamaModelManager` (`contracts.ModelManager`): one server at a time, fair queue (doctor first, clerk held 90 s after doctor use), idle unload, crash restart, memory-pressure fallback, downloads, follow-up downloads (`start_followups`), status/events; specialists are download-only |
| `client.py` | `LlamaClient` (`contracts.ModelClient`), bound to a role; OpenAI-compatible streaming, tools, `json_schema`, images, thinking budget |
| `server.py` | one `llama-server` process: find the binary, flags, health wait, stop; `MEDIKA_LLAMA_SERVER`, `MEDIKA_NO_HOMEBREW` |
| `supervisor.py` | stand-alone parent-death watchdog (lifeline pipe on stdin); never imported |
| `memory.py` | `sample_memory()` (sysctl, memory_pressure) and the pure `PressurePolicy` |
| `catalog.py` | file layout `models/<family>/<file>`, installed checks, model choice, `recommended`/`followups`, install plan, remembered installer flags (`install.json`), Qwen links |
| `download.py` | parallel ranged, resumable, sha256-verified downloads; `MEDIKA_HF_ENDPOINT` |
| `__main__.py` | installer commands: `python -m medika.runtime plan|install-models|fetch|link-qwen|find-llama` |

Tests: `server/tests/runtime/` use a fake `llama-server` (`fake_llama_server.py`) and a fake
Hugging Face (`test_runtime_download.py`); no real model, no network.

Never kill a `llama-server` you did not start. Never install or call Ollama.
