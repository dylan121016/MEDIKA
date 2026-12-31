"""load_specialists: cheap, honest, lazy; and the app picks the specialists up."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from medika.contracts import Specialist, SpecialistInput
from medika.errors import BadRequest, ModelUnavailable
from medika.specialists import ADDONS, catalogue, describe, find, load_specialists

HEAVY = ("mlx", "openmed", "tokenizers", "transformers", "torch", "huggingface_hub")


def test_loading_imports_nothing_heavy_and_reads_no_weights(tmp_path):
    code = (
        "import sys, json\n"
        "from pathlib import Path\n"
        "import medika.app\n"
        "from medika.specialists import load_specialists\n"
        "s = load_specialists(Path(sys.argv[1]))\n"
        "ok = [x.available() for x in s]\n"
        f"print(json.dumps([m for m in {HEAVY!r} if m in sys.modules]))\n"
    )
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True,
                         check=True, env={"MEDIKA_HOME": str(tmp_path), "MEDIKA_MODELS_DIR": str(tmp_path / "m"),
                                          "PATH": "/usr/bin:/bin"})
    assert json.loads(out.stdout.strip().splitlines()[-1]) == []


def test_specialists_follow_the_protocol_and_are_unavailable_without_files(medika_home):
    specs = load_specialists(medika_home)
    assert [s.name for s in specs] == ["openmed-tagger", "openmed-deid", "openfda-medicine-labels"]
    for s in specs:
        assert isinstance(s, Specialist)
        assert s.available() is False
    assert find(specs, "ner") is None


async def test_run_refuses_politely_when_not_installed(medika_home):
    tagger, deid, _ = load_specialists(medika_home)
    with pytest.raises(ModelUnavailable):
        await tagger.run("ner", SpecialistInput(text="asthma"))
    with pytest.raises(ModelUnavailable):
        await deid.run("deid", SpecialistInput(text="Jane Doe"))
    with pytest.raises(BadRequest):
        await tagger.run("deid", SpecialistInput(text="x"))
    empty = await tagger.run("ner", SpecialistInput(text="  "))
    assert empty.entities == []


def test_partial_download_is_not_ready(medika_home):
    repo = catalogue.PII_REPO
    d = catalogue.repo_dir(repo, medika_home)
    d.mkdir(parents=True)
    for f in repo.files:
        (d / f.name).write_bytes(b"x" * (f.bytes if f.bytes < 10_000 else 10))  # weights truncated
    assert catalogue.repo_installed(repo, medika_home) is False


def test_catalogue_is_complete_and_plain():
    for a in ADDONS:
        assert a.summary and a.licence == "Apache-2.0" and a.size_bytes > 0
        assert "model" not in a.summary.lower()
        for r in a.repos:
            assert len(r.revision) == 40 and r.files
    rows = describe()
    assert {r["id"] for r in rows} == {"openmed-tagger", "openmed-deid"}
    assert all(r["ready"] is False for r in rows)


def test_app_builds_with_specialists(app):
    assert [s.name for s in app.state.services.specialists] == ["openmed-tagger", "openmed-deid", "openfda-medicine-labels"]


def test_rxnorm_table_ships_with_the_code():
    table = Path(catalogue.__file__).parent / "data" / "rxnorm_names.tsv"
    first = table.read_text(encoding="utf-8").splitlines()[0]
    assert "public domain" in first
    assert table.stat().st_size < 1_000_000
