"""knowledge.references: MedlinePlus seed, offline index build, search, snippets. No network."""

from __future__ import annotations

import ast
import inspect
import io
import stat
import zipfile
from pathlib import Path

import pytest

from medika.knowledge import references as R

SYNTHETIC_XML = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE health-topics PUBLIC "-//NLM//DTD health-topics //EN" "https://medlineplus.gov/xml/mplus_topics.dtd">
<health-topics total="4" date-generated="11/30/2026 02:30:06">
<health-topic meta-desc="Croup is a childhood infection. Learn more." title="Croup" url="https://medlineplus.gov/croup.html" id="1" language="English" date-created="01/01/2000">
<also-called>Laryngotracheobronchitis</also-called>
<full-summary>&lt;p&gt;Croup is an infection of the vocal cords, voice box, and windpipe. It makes a &lt;a href="https://medlineplus.gov/cough.html"&gt;barking cough&lt;/a&gt;.&lt;/p&gt;
&lt;p&gt;Call your provider if your child:&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Has noisy breathing at rest&lt;/li&gt;&lt;li&gt;Has trouble swallowing&lt;/li&gt;&lt;/ul&gt;</full-summary>
<group url="https://medlineplus.gov/children.html" id="9">Children</group>
<see-reference>Barking cough</see-reference>
<site title="Croup (A.D.A.M.)" url="https://medlineplus.gov/ency/article/000959.htm" language-mapped-url="x"><information-category>Overviews</information-category></site>
</health-topic>
<health-topic meta-desc="El crup." title="Crup" url="https://medlineplus.gov/spanish/croup.html" id="2" language="Spanish" date-created="01/01/2000">
<full-summary>&lt;p&gt;El crup es una infeccion.&lt;/p&gt;</full-summary>
</health-topic>
<health-topic meta-desc="Eczema is a general term for different types of rashes." title="Eczema" url="https://medlineplus.gov/eczema.html" id="3" language="English" date-created="01/01/2000">
<full-summary></full-summary>
</health-topic>
<health-topic meta-desc="Iron." title="Iron" url="https://medlineplus.gov/iron.html" id="4" language="English" date-created="01/01/2000">
<also-called>Fe</also-called>
<full-summary>&lt;p&gt;Iron is a mineral that the body needs for growth and development.&lt;/p&gt;</full-summary>
</health-topic>
</health-topics>
"""


@pytest.fixture
def xml_file(tmp_path: Path) -> Path:
    p = tmp_path / "mplus_topics_2026-11-30.xml"
    p.write_text(SYNTHETIC_XML, "utf-8")
    return p


# ---------------------------------------------------------------- parsing


def test_parse_topics_keeps_english_summaries_only(xml_file: Path) -> None:
    refs = {r.id: r for r in R.parse_topics(xml_file)}
    assert set(refs) == {"medlineplus:croup", "medlineplus:eczema", "medlineplus:iron"}
    croup = refs["medlineplus:croup"]
    assert croup.title == "Croup"
    assert croup.url == "https://medlineplus.gov/croup.html"
    assert croup.also_called == ("Laryngotracheobronchitis", "Barking cough")
    assert "<" not in croup.text and "barking cough" in croup.text
    assert "- Has noisy breathing at rest\n- Has trouble swallowing" in croup.text
    assert "A.D.A.M." not in croup.text  # linked (copyrighted) sites are never kept
    # empty summary: the page description stands in
    assert refs["medlineplus:eczema"].text.startswith("Eczema is a general term")
    assert R.xml_date(xml_file) == "2026-11-30"


def test_html_to_text_paragraphs_and_bullets() -> None:
    text = R.html_to_text("<p>One &amp; two.</p><ul><li>a</li><li>b</li></ul><p>End.</p>")
    assert text == "One & two.\n\n- a\n- b\n\nEnd."


# ---------------------------------------------------------------- seed


def test_seed_is_valid_and_attributed() -> None:
    data = R.seed_data()
    topics = data["topics"]
    assert 80 <= len(topics) <= 160
    assert data["xml_date"] and data["attribution"] == R.ATTRIBUTION
    ids = [t["id"] for t in topics]
    assert len(ids) == len(set(ids))
    for t in topics:
        assert t["id"].startswith("medlineplus:")
        assert t["url"].startswith("https://medlineplus.gov/") and t["url"].endswith(".html")
        assert t["title"] and len(t["text"]) > 40
        assert "<" not in t["text"]


def test_search_uses_seed_without_index(medika_home: Path) -> None:
    assert not R.index_path().exists()
    assert R.search("my toddler has a fever")[0].id == "medlineplus:fever"
    assert R.search("what is HbA1c")[0].id == "medlineplus:a1c"
    ids = [r.id for r in R.search("LDL bad cholesterol", limit=3)]
    assert "medlineplus:ldlthebadcholesterol" in ids
    assert R.search("barking cough at night in a child", limit=5)
    assert R.search("") == [] and R.search("the and of") == []
    assert len(R.search("cough", limit=2)) == 2


@pytest.mark.parametrize(
    "query",
    ['chest "pain" OR (', "NEAR(a b)", "*", '"', "AND OR NOT", "title:fever", "fever^2",
     "-fever", "a*b", "ç'est la fièvre 😷", "x" * 5000, "{}[]", "fever\x00cough"],
)
def test_search_tolerates_any_text(query: str) -> None:
    results = R.search(query)
    assert isinstance(results, list)


def test_get_from_seed() -> None:
    ref = R.get("medlineplus:fever")
    assert ref is not None and ref.title == "Fever" and ref.source == "MedlinePlus"
    assert R.get("medlineplus:nope") is None
    assert R.get("") is None


# ---------------------------------------------------------------- building the index


def test_build_index_from_local_file(xml_file: Path, medika_home: Path) -> None:
    seen: list[float] = []
    result = R.build_index(source=xml_file, progress=lambda f, m: seen.append(f))
    path = R.index_path()
    assert path == medika_home / "knowledge" / "medlineplus.db"
    assert result["topics"] == 3 and result["path"] == str(path) and result["date"] == "2026-11-30"
    assert path.is_file() and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert seen and seen[-1] == 1.0

    # the index now answers
    assert [r.id for r in R.search("barking cough")] == ["medlineplus:croup"]
    assert R.search("laryngotracheobronchitis")[0].id == "medlineplus:croup"
    # a topic only in the seed is still found by id
    assert R.get("medlineplus:fever") is not None
    assert R.get("medlineplus:iron").text.startswith("Iron is a mineral")


def test_build_index_from_zip_and_custom_dest(xml_file: Path, tmp_path: Path) -> None:
    zpath = tmp_path / "mplus_topics_compressed_2026-11-30.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.write(xml_file, "mplus_topics_2026-11-30.xml")
    dest = tmp_path / "elsewhere"
    result = R.build_index(dest, source=zpath)
    assert result["topics"] == 3
    assert (dest / "medlineplus.db").is_file()


def test_rebuild_is_atomic(xml_file: Path, tmp_path: Path, medika_home: Path) -> None:
    R.build_index(source=xml_file)
    path = R.index_path()

    # a broken source leaves the existing index in place
    bad = tmp_path / "bad.xml"
    bad.write_text("<health-topics><health-topic", "utf-8")
    with pytest.raises(Exception):
        R.build_index(source=bad)
    empty = tmp_path / "empty.xml"
    empty.write_text("<health-topics></health-topics>", "utf-8")
    with pytest.raises(RuntimeError):
        R.build_index(source=empty)
    assert R.search("croup")[0].id == "medlineplus:croup"

    # a new source replaces it
    newer = tmp_path / "newer.xml"
    newer.write_text(SYNTHETIC_XML.replace("Croup", "Hoarse croup"), "utf-8")
    R.build_index(source=newer)
    assert R.get("medlineplus:croup").title == "Hoarse croup"
    leftovers = [p.name for p in path.parent.iterdir() if p.name != "medlineplus.db"]
    assert leftovers == []


def test_corrupt_index_falls_back_to_seed(medika_home: Path) -> None:
    path = R.index_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a database")
    assert R.search("fever")[0].id == "medlineplus:fever"


def test_cli_build(xml_file: Path, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert R.cli_build(["--dest", str(tmp_path / "k"), "--source", str(xml_file)]) == 0
    out = capsys.readouterr()
    assert "Indexed 3 health topics" in out.out
    assert R.cli_build(["--source", str(tmp_path / "missing.xml")]) == 1


def test_module_main_build(xml_file: Path, tmp_path: Path) -> None:
    from medika.knowledge.__main__ import main

    assert main(["build", "--dest", str(tmp_path / "m"), "--source", str(xml_file)]) == 0
    assert main(["nope"]) == 2


# ---------------------------------------------------------------- the download path (mocked)


def test_discover_url_prefers_newest_zip(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.request

    page = (
        '<a href="https://medlineplus.gov/xml/mplus_topics_2026-12-04.xml">x</a>'
        '<a href="https://medlineplus.gov/xml/mplus_topics_compressed_2026-12-04.zip">x</a>'
        '<a href="https://medlineplus.gov/xml/mplus_topics_compressed_2026-12-05.zip">x</a>'
        '<a href="https://evil.example/xml/mplus_topics_compressed_2027-01-01.zip">x</a>'
    )

    class Resp(io.BytesIO):
        headers: dict = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["ua"] = req.get_header("User-agent")
        return Resp(page.encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert R.discover_url() == "https://medlineplus.gov/xml/mplus_topics_compressed_2026-12-05.zip"
    assert seen["ua"] == R.USER_AGENT


def test_build_index_download_path(
    xml_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.write(xml_file, "mplus_topics_2026-11-30.xml")
        zf.writestr("../evil.txt", "nope")
    url = "https://medlineplus.gov/xml/mplus_topics_compressed_2026-11-30.zip"
    monkeypatch.setattr(R, "discover_url", lambda: url)

    def fake_fetch(u, dest, progress, start, span):
        assert u == url
        Path(dest).write_bytes(buf.getvalue())

    monkeypatch.setattr(R, "_fetch", fake_fetch)
    result = R.build_index(tmp_path / "k")
    assert result["topics"] == 3 and result["source_url"] == url
    assert not (tmp_path / "evil.txt").exists()


def test_no_network_import_at_module_level() -> None:
    tree = ast.parse(inspect.getsource(R))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = [a.name for n in top for a in n.names] + [
        n.module or "" for n in top if isinstance(n, ast.ImportFrom)
    ]
    assert not any("urllib" in n or "http" in n or "socket" in n for n in names)


# ---------------------------------------------------------------- snippets


def test_snippet_respects_length_and_words() -> None:
    ref = R.get("medlineplus:fever")
    assert ref is not None
    s = R.snippet(ref, 200)
    assert len(s) <= 200 and s.endswith(".")
    assert ref.text.startswith(s)
    short = R.Reference(id="x:y", title="t", url="u", text="Short text.")
    assert R.snippet(short, 600) == "Short text."
    long_word = R.Reference(id="x:y", title="t", url="u", text="word " * 300)
    s2 = R.snippet(long_word, 50)
    assert len(s2) <= 50 and s2.endswith("…") and "wor…" not in s2
