"""The tour is its own server, never a seed operation on a personal vault."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from medika import config
from medika.cli import main
from medika.sample import sample_app


def test_sample_never_reads_or_modifies_home_and_keeps_consent_separate(tmp_path, monkeypatch):
    home = tmp_path / "existing"
    home.mkdir()
    (home / "medika.db").write_bytes(b"this must not be opened")
    monkeypatch.setenv(config.ENV_HOME, str(home))
    monkeypatch.setenv(config.ENV_SHELL_SECRET, "private")
    monkeypatch.setenv(config.ENV_MODELS_DIR, str(home / "models"))
    with sample_app() as app:
        services = app.state.services
        work = services.home
        assert config.vault_dir() == work and work != home
        assert services.vault.encrypted and not (work / "vault.key").exists()
        assert services.shell_secret is None and config.models_dir() == work / "models"
        with TestClient(app) as client:
            assert client.get("/api/status").status_code == 401
            client.headers["X-MEDIKA-Token"] = services.token
            status = client.get("/api/status").json()
            assert status["sample"] and status["onboarding_done"]
            assert not status["ready"] and not status["consent_accepted"]
            assert client.get("/api/members").status_code == 403
            assert client.post("/api/consent", json={"accepted": True}).is_success
            family = client.get("/api/members").json()
            assert {m["name"].split()[0] for m in family} >= {"Daniel", "Elena", "Lucy", "Rosa"}
            for verb, path in [
                ("POST", "/api/imports"), ("POST", "/api/imports/path"), ("POST", "/api/upload"),
                ("POST", "/api/vault/export"), ("POST", "/api/vault/restore"), ("POST", "/api/vault/erase?models=true"),
                ("DELETE", "/api/models/example"), ("POST", "/api/models/example/download"),
                ("POST", f"/api/members/{family[0]['id']}/lab-entry"),
            ]:
                result = client.request(verb, path)
                assert result.status_code == 403 and "sample_only" in result.text
    assert not work.parent.exists()
    assert config.vault_dir() == home and os.environ[config.ENV_SHELL_SECRET] == "private"
    assert config.models_dir() == home / "models"
    assert list(home.iterdir()) == [home / "medika.db"] and (home / "medika.db").read_bytes() == b"this must not be opened"


def test_only_opted_in_known_local_weights_link_to_the_temporary_directory(tmp_path, monkeypatch):
    from medika.runtime import catalog

    monkeypatch.setenv(config.ENV_MODELS_DIR, str(tmp_path))
    spec = next(s for s in config.MODEL_CATALOGUE if s.role == "doctor")
    paths = []
    for f in spec.files:
        path = catalog.file_path(spec, f.name, tmp_path)
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"synthetic")
        paths.append(path)
    (paths[0].parent / "private.txt").write_text("unrelated")
    monkeypatch.setattr(catalog, "is_installed", lambda s, folder: s.id == spec.id and folder == tmp_path)
    with sample_app(installed=True) as app:
        links = list((app.state.services.home / "models").rglob("*"))
        assert {p.resolve() for p in links if p.is_file()} == set(paths)
        assert all(p.suffix == ".gguf" and p.is_file() for p in links if p.is_symlink())
    assert all(p.read_bytes() == b"synthetic" for p in paths)


@pytest.mark.parametrize("flag", ["--vault", "--token", "--port"])
def test_demo_cannot_point_at_a_personal_vault_or_override_the_token(flag):
    with pytest.raises(SystemExit) as error:
        main(["demo", flag, str(Path.cwd())])
    assert error.value.code == 2
