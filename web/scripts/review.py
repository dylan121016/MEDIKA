"""Run the built UI and real API on a disposable synthetic family vault. See make test-review."""
import os
import secrets
import subprocess
import threading
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import uvicorn

from medika.app import create_app
from medika.cli import _bind
from medika.db.demo import seed
from medika.db.testing import accept_consent, temp_vault
from medika.testing import FakeModelManager


@contextmanager
def running(app, label="REVIEW"):
    with _bind(0) as sock:
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            yield {label + "_PORT": str(sock.getsockname()[1]), label + "_TOKEN": app.state.services.token}
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def run_ui(app, script, **extra):
    with running(app) as env:
        subprocess.run(
            ["node", script], cwd=Path(__file__).parent, check=True, timeout=180,
            env={**os.environ, **env, **extra},
        )


def main():
    from medika.sample import sample_app

    # Pin the fictional collection dates asserted in sample.mjs. Normal tours roll forward.
    with sample_app(today=date(2026, 12, 12)) as app, temp_vault(encrypted=True) as empty:
        other = create_app(empty.home, vault=empty, model_manager=FakeModelManager(), specialists=[])
        with running(other, "NEIGHBOR") as env:
            run_ui(app, "sample.mjs", **env)
    with temp_vault() as vault:
        os.environ["MEDIKA_HOME"] = str(vault.home)
        accept_consent(vault)
        vault.set_meta("onboarding_done", "1")
        seed(vault)
        app = create_app(vault.home, token=secrets.token_urlsafe(32), vault=vault,
                         model_manager=FakeModelManager(), specialists=[])
        run_ui(app, "review.mjs")


if __name__ == "__main__":
    main()
