"""Offline plain-language references: MedlinePlus health topics. Owner: brain.

MedlinePlus health-topic summaries are written by the U.S. National Library of Medicine and
are in the public domain (docs/sources.md quotes the terms). MEDIKA never fetches a page while
answering: references come from

1. a full index built once at install by ``medika knowledge build`` (``build_index``), which
   downloads the current health-topics XML, keeps English topics and their summaries, and
   writes a SQLite FTS5 database under ``<vault>/knowledge/medlineplus.db``; or
2. a small bundled seed (``data/medlineplus_seed.json``) so answers still have references
   before that runs.

The download in ``build_index`` is the only network access in this module, it is started by
the user, and it carries no family data. URLs are shown to the user, never fetched by the app.
Attribution: "Source: MedlinePlus, National Library of Medicine."
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from importlib import resources
from pathlib import Path
from typing import Any

from medika import config
from medika.contracts import now_iso

ATTRIBUTION = "Source: MedlinePlus, National Library of Medicine."
XML_INDEX_URL = "https://medlineplus.gov/xml.html"
XML_URL_PREFIX = "https://medlineplus.gov/xml/"
USER_AGENT = "MEDIKA/0.1 (+offline health reference index)"
INDEX_FILE = "medlineplus.db"
SEED_FILE = "medlineplus_seed.json"
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024  # the zip is ~5 MB and the XML ~30 MB today

_TOPIC_URL = re.compile(r"^https://medlineplus\.gov/([a-z0-9]+)\.html$")
_ZIP_HREF = re.compile(
    r"https://medlineplus\.gov/xml/mplus_topics_compressed_(\d{4}-\d{2}-\d{2})\.zip"
)
_XML_HREF = re.compile(r"https://medlineplus\.gov/xml/mplus_topics_(\d{4}-\d{2}-\d{2})\.xml")


@dataclass(frozen=True)
class Reference:
    id: str  # "medlineplus:<slug>", slug from the topic URL (stable)
    title: str
    url: str  # shown to the user, never fetched by the app
    text: str  # plain-text summary, paragraphs separated by blank lines
    source: str = "MedlinePlus"
    also_called: tuple[str, ...] = field(default=())


# ---------------------------------------------------------------- paths


def index_path(home: Path | None = None) -> Path:
    """Where the full index lives: ``<vault>/knowledge/medlineplus.db`` (resolved at call time)."""
    return (home or config.vault_dir()) / "knowledge" / INDEX_FILE


# ---------------------------------------------------------------- HTML to plain text


class _TextExtractor(HTMLParser):
    """Summary HTML (p, ul/ol/li, a, b, i) to plain text with paragraphs and '- ' bullets."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self.current: list[str] = []
        self.list_depth = 0

    def _flush(self, prefix: str = "") -> None:
        text = re.sub(r"\s+", " ", "".join(self.current)).strip()
        if text:
            self.blocks.append(prefix + text)
        self.current = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("p", "div", "ul", "ol", "h1", "h2", "h3", "h4", "br"):
            self._flush()
        if tag in ("ul", "ol"):
            self.list_depth += 1
        elif tag == "li":
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag == "li":
            self._flush("- ")
        elif tag in ("p", "div", "h1", "h2", "h3", "h4"):
            self._flush()
        elif tag in ("ul", "ol"):
            self._flush()
            self.list_depth = max(0, self.list_depth - 1)

    def handle_data(self, data: str) -> None:
        self.current.append(data)

    def text(self) -> str:
        self._flush()
        out: list[str] = []
        for block in self.blocks:
            # bullets of one list stay together; other blocks are separate paragraphs
            if out and block.startswith("- ") and out[-1].startswith("- "):
                out[-1] += "\n" + block
            else:
                out.append(block)
        return "\n\n".join(out)


def html_to_text(fragment: str) -> str:
    parser = _TextExtractor()
    parser.feed(fragment)
    parser.close()
    return parser.text()


# ---------------------------------------------------------------- parsing the XML


def parse_topics(xml_path: Path) -> Iterator[Reference]:
    """English health topics from a MedlinePlus ``mplus_topics_*.xml`` file, streamed.

    Only the topic's own summary is kept (public domain); linked sites (some copyrighted,
    e.g. A.D.A.M. encyclopedia articles) are ignored. ElementTree never fetches the external
    DTD the file names.
    """
    import xml.etree.ElementTree as ET

    for _event, el in ET.iterparse(str(xml_path), events=("end",)):
        if el.tag != "health-topic":
            continue
        try:
            if el.get("language") != "English":
                continue
            url = (el.get("url") or "").strip()
            m = _TOPIC_URL.match(url)
            title = (el.get("title") or "").strip()
            summary_el = el.find("full-summary")
            raw = (summary_el.text if summary_el is not None else None) or ""
            if not m or not title:
                continue
            # A few topics ship an empty summary; their short page description stands in.
            text = html_to_text(raw) or html.unescape(el.get("meta-desc") or "").strip()
            if not text:
                continue
            names: list[str] = []
            seen = {title.lower()}
            for tag in ("also-called", "see-reference"):
                for child in el.findall(tag):
                    name = html.unescape((child.text or "").strip())
                    if name and name.lower() not in seen:
                        seen.add(name.lower())
                        names.append(name)
            yield Reference(
                id=f"medlineplus:{m.group(1)}", title=title, url=url, text=text,
                also_called=tuple(names),
            )
        finally:
            el.clear()


def xml_date(xml_path: Path) -> str | None:
    """``date-generated`` of the file as YYYY-MM-DD, read from the first few KB."""
    with open(xml_path, "rb") as fh:
        head = fh.read(4096).decode("utf-8", "replace")
    m = re.search(r'date-generated="(\d{2})/(\d{2})/(\d{4})', head)
    return f"{m.group(3)}-{m.group(1)}-{m.group(2)}" if m else None


# ---------------------------------------------------------------- the FTS database

_SCHEMA = (
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE VIRTUAL TABLE topics USING fts5("
    " id UNINDEXED, title, also_called, text, url UNINDEXED, names UNINDEXED,"
    " tokenize = 'porter unicode61 remove_diacritics 2')",
)
# bm25 column weights: id, title, also_called, text, url, names
_BM25 = "bm25(topics, 0.0, 3.0, 2.0, 1.0, 0.0, 0.0)"


def _write_db(path: Path, refs: list[Reference], meta: dict[str, str]) -> None:
    conn = sqlite3.connect(path)
    try:
        for stmt in _SCHEMA:
            conn.execute(stmt)
        conn.executemany(
            "INSERT INTO topics(id, title, also_called, text, url, names) VALUES (?,?,?,?,?,?)",
            [
                (r.id, r.title, " ; ".join(r.also_called), r.text, r.url,
                 json.dumps(list(r.also_called), ensure_ascii=False))
                for r in refs
            ],
        )
        conn.executemany("INSERT INTO meta(key, value) VALUES (?, ?)", list(meta.items()))
        conn.commit()
    finally:
        conn.close()


def _row_to_ref(row: sqlite3.Row | tuple) -> Reference:
    rid, title, url, text, names = row
    return Reference(
        id=rid, title=title, url=url, text=text,
        also_called=tuple(json.loads(names or "[]")),
    )


# ---------------------------------------------------------------- seed (bundled)

_seed_lock = threading.RLock()  # re-entered by get() when it falls back to the seed
_seed_conn: sqlite3.Connection | None = None
_seed_meta: dict[str, Any] = {}


def seed_data() -> dict[str, Any]:
    raw = resources.files("medika.knowledge").joinpath("data", SEED_FILE).read_text("utf-8")
    return json.loads(raw)


def _seed_db() -> sqlite3.Connection:
    """The bundled seed as an in-memory FTS5 database (built once per process)."""
    global _seed_conn, _seed_meta
    with _seed_lock:
        if _seed_conn is None:
            data = seed_data()
            refs = [
                Reference(
                    id=t["id"], title=t["title"], url=t["url"], text=t["text"],
                    also_called=tuple(t.get("also_called", ())),
                )
                for t in data["topics"]
            ]
            conn = sqlite3.connect(":memory:", check_same_thread=False)
            for stmt in _SCHEMA:
                conn.execute(stmt)
            conn.executemany(
                "INSERT INTO topics(id, title, also_called, text, url, names) "
                "VALUES (?,?,?,?,?,?)",
                [
                    (r.id, r.title, " ; ".join(r.also_called), r.text, r.url,
                     json.dumps(list(r.also_called), ensure_ascii=False))
                    for r in refs
                ],
            )
            conn.commit()
            _seed_meta = {k: v for k, v in data.items() if k != "topics"}
            _seed_conn = conn
        return _seed_conn


class _Source:
    """One open database (the built index or the seed) for a single lookup."""

    def __init__(self, home: Path | None) -> None:
        path = index_path(home)
        self.conn: sqlite3.Connection | None = None
        self.shared = False
        if path.is_file():
            try:
                conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
                conn.execute("SELECT 1 FROM topics LIMIT 1")
                self.conn = conn
            except sqlite3.Error:
                self.conn = None
        if self.conn is None:
            self.conn = _seed_db()
            self.shared = True

    def close(self) -> None:
        if self.conn is not None and not self.shared:
            self.conn.close()

    def __enter__(self) -> sqlite3.Connection:
        assert self.conn is not None
        if self.shared:
            _seed_lock.acquire()
        return self.conn

    def __exit__(self, *exc: object) -> None:
        if self.shared:
            _seed_lock.release()
        self.close()


# ---------------------------------------------------------------- search

_STOPWORDS = frozenset(
    """a about above after again against all am an and any are as at be because been before
    being below between both but by can could did do does doing down during each few for from
    further had has have having he her here hers herself him himself his how i if in into is it
    its itself just me might more most my myself no nor not now of off on once only or other
    our ours ourselves out over own same she should so some such than that the their theirs
    them themselves then there these they this those through to too under until up very was
    we were what when where which while who whom why will with would you your yours yourself
    yourselves get got getting im ive dont doesnt isnt whats hes shes theyre thats lot lots
    also really thing things kind sort much many please tell know mean means meaning normal
    okay ok think thinks worried worry wondering wonder something anything medika""".split()
)
_MAX_TERMS = 16


_CANDIDATES = 40


def _terms(query: str) -> list[str]:
    terms: list[str] = []
    for tok in re.findall(r"[^\W_]+", query.lower()):
        if len(tok) < 2 and not tok.isdigit():
            continue
        if tok in _STOPWORDS or tok in terms:
            continue
        terms.append(tok)
        if len(terms) >= _MAX_TERMS:
            break
    return terms


def _match_expr(query: str) -> str | None:
    """User text to a safe FTS5 expression: quoted terms joined with OR, stopwords dropped."""
    terms = _terms(query)
    if not terms:
        return None
    return " OR ".join(f'"{t}"' for t in terms)


def _stem(word: str) -> str:
    """A crude stem, only for re-ranking (FTS itself uses the porter tokenizer)."""
    for suffix in ("ies", "es", "s", "ing", "ed"):
        if len(word) > len(suffix) + 3 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _stems(text: str) -> set[str]:
    return {_stem(t) for t in re.findall(r"[^\W_]+", text.lower()) if t not in _STOPWORDS}


def _rerank(terms: list[str], rows: list[tuple]) -> list[tuple]:
    """Order bm25 candidates so a topic that *is* the question wins over a side mention.

    Key: how many query terms the topic contains at all, plus a bonus for how much of its
    title (or one of its other names) the query covers; bm25 breaks ties. "My toddler has a
    fever" then finds Fever before Toddler Development.
    """
    q = {_stem(t) for t in terms}
    scored = []
    for rank, row in enumerate(rows):
        _rid, title, _url, text, names = row
        doc = _stems(f"{title} {text} {' '.join(json.loads(names or '[]'))}")
        coverage = len(q & doc)
        name_cover = 0.0
        for name in [title, *json.loads(names or "[]")]:
            words = _stems(name)
            if words:
                name_cover = max(name_cover, len(words & q) / len(words))
        scored.append((-(coverage + 2.5 * name_cover), rank, row))
    scored.sort(key=lambda s: (s[0], s[1]))
    return [s[2] for s in scored]


def topic_names(*, home: Path) -> list[tuple[str, str, list[str]]]:
    """Public titles and alternate names, excluding the articles and any user data."""
    with _Source(home) as conn:
        return [(rid, title, json.loads(names or "[]")) for rid, title, names in
                conn.execute("SELECT id, title, names FROM topics ORDER BY title")]


def search(query: str, limit: int = 3, *, home: Path | None = None) -> list[Reference]:
    """Best-matching references for any user text (built index if present, else the seed)."""
    terms = _terms(query or "")
    if not terms or limit <= 0:
        return []
    expr = " OR ".join(f'"{t}"' for t in terms)
    with _Source(home) as conn:
        try:
            rows = conn.execute(
                f"SELECT id, title, url, text, names FROM topics WHERE topics MATCH ? "
                f"ORDER BY {_BM25} LIMIT ?",
                (expr, max(int(limit), _CANDIDATES)),
            ).fetchall()
        except sqlite3.Error:
            return []
    return [_row_to_ref(r) for r in _rerank(terms, rows)[: int(limit)]]


def get(ref_id: str, *, home: Path | None = None) -> Reference | None:
    """One reference by id, from the built index, else the seed."""
    if not ref_id:
        return None
    with _Source(home) as conn:
        row = conn.execute(
            "SELECT id, title, url, text, names FROM topics WHERE id = ?", (ref_id,)
        ).fetchone()
    if row is None and index_path(home).is_file():
        with _seed_lock:
            row = _seed_db().execute(
                "SELECT id, title, url, text, names FROM topics WHERE id = ?", (ref_id,)
            ).fetchone()
    return _row_to_ref(row) if row else None


_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def snippet(ref: Reference, max_chars: int = 600) -> str:
    """The opening sentences of a reference, up to ``max_chars``, never cut mid-word."""
    text = ref.text.strip()
    if len(text) <= max_chars:
        return text
    out = ""
    for sentence in _SENTENCE.split(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        candidate = f"{out} {sentence}".strip() if out else sentence
        if len(candidate) > max_chars:
            break
        out = candidate
    if out:
        return out
    cut = text[: max_chars - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:") + "…"


# ---------------------------------------------------------------- building the full index

Progress = Callable[[float, str], None]


def _fetch(url: str, dest: Path, progress: Progress | None, start: float, span: float) -> None:
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        while chunk := resp.read(1 << 16):
            got += len(chunk)
            if got > MAX_DOWNLOAD_BYTES:
                raise RuntimeError("The download was larger than expected, so it was stopped.")
            out.write(chunk)
            if progress and total:
                progress(start + span * got / total, "Downloading health topics…")


def discover_url() -> str:
    """The newest health-topics file listed on medlineplus.gov/xml.html (zip preferred)."""
    import urllib.request

    req = urllib.request.Request(XML_INDEX_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        page = resp.read(2 * 1024 * 1024).decode("utf-8", "replace")
    zips = sorted(set(_ZIP_HREF.findall(page)))
    if zips:
        return f"{XML_URL_PREFIX}mplus_topics_compressed_{zips[-1]}.zip"
    xmls = sorted(set(_XML_HREF.findall(page)))
    if xmls:
        return f"{XML_URL_PREFIX}mplus_topics_{xmls[-1]}.xml"
    raise RuntimeError("Could not find the health topics file on MedlinePlus.")


def _unzip_xml(zip_path: Path, dest: Path) -> None:
    import shutil
    import zipfile

    with zipfile.ZipFile(zip_path) as zf:
        names = [
            n for n in zf.namelist()
            if re.fullmatch(r"mplus_topics_\d{4}-\d{2}-\d{2}\.xml", n)
        ]
        if not names:
            raise RuntimeError("The health topics download did not contain the expected file.")
        info = zf.getinfo(names[0])
        if info.file_size > MAX_DOWNLOAD_BYTES:
            raise RuntimeError("The health topics file was larger than expected.")
        with zf.open(info) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)


def build_index(
    dest: Path | None = None,
    *,
    source: Path | None = None,
    progress: Progress | None = None,
) -> dict[str, Any]:
    """Build the full offline reference index (the user starts this; it runs at install).

    ``dest`` is the directory for ``medlineplus.db`` (default: ``<vault>/knowledge``).
    ``source`` is a local ``mplus_topics_*.xml`` (or the compressed zip) to use instead of
    downloading. The new database is written beside the old one and swapped in atomically.
    """
    started = time.monotonic()
    dest_dir = Path(dest) if dest is not None else index_path().parent
    dest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    report = progress or (lambda _f, _m: None)

    with tempfile.TemporaryDirectory(prefix="medika-knowledge-") as tmp_name:
        tmp = Path(tmp_name)
        source_url: str | None = None
        if source is None:
            report(0.0, "Finding the latest health topics…")
            source_url = discover_url()
            download = tmp / ("topics.zip" if source_url.endswith(".zip") else "topics.xml")
            _fetch(source_url, download, progress, 0.05, 0.55)
            src = download
        else:
            src = Path(source)
        if src.suffix.lower() == ".zip":
            xml_path = tmp / "topics.xml"
            _unzip_xml(src, xml_path)
        else:
            xml_path = src

        report(0.6, "Reading health topics…")
        refs = list(parse_topics(xml_path))
        if not refs:
            raise RuntimeError("No health topics were found in the file.")
        date = xml_date(xml_path)

        report(0.85, "Indexing…")
        final = dest_dir / INDEX_FILE
        fd, tmp_db_name = tempfile.mkstemp(prefix=".medlineplus-", suffix=".db", dir=dest_dir)
        os.close(fd)
        tmp_db = Path(tmp_db_name)
        try:
            tmp_db.unlink()  # sqlite creates it fresh
            _write_db(
                tmp_db, refs,
                {"source": "MedlinePlus", "source_url": source_url or str(src),
                 "date": date or "", "topics": str(len(refs)), "built_at": now_iso()},
            )
            os.chmod(tmp_db, 0o600)
            os.replace(tmp_db, final)
        finally:
            if tmp_db.exists():
                tmp_db.unlink()

    report(1.0, "Done.")
    return {
        "topics": len(refs),
        "path": str(final),
        "source_url": source_url or str(src),
        "date": date,
        "bytes": final.stat().st_size,
        "seconds": round(time.monotonic() - started, 1),
    }


def cli_build(argv: list[str] | None = None) -> int:
    """``medika knowledge build [--dest DIR] [--source FILE]``."""
    parser = argparse.ArgumentParser(
        prog="medika knowledge build",
        description="Download MedlinePlus health topics and build MEDIKA's offline reference index.",
    )
    parser.add_argument("--dest", type=Path, default=None,
                        help="directory for medlineplus.db (default: <vault>/knowledge)")
    parser.add_argument("--source", type=Path, default=None,
                        help="use a local mplus_topics XML or zip instead of downloading")
    args = parser.parse_args(argv)

    last = [-1]

    def progress(fraction: float, message: str) -> None:
        pct = int(fraction * 100)
        if pct // 10 != last[0] // 10 or pct == 100:
            last[0] = pct
            print(f"{pct:3d}%  {message}", file=sys.stderr, flush=True)

    try:
        result = build_index(args.dest, source=args.source, progress=progress)
    except Exception as exc:  # plain words, no traceback for people
        print(f"Could not build the health reference index: {exc}", file=sys.stderr)
        return 1
    print(
        f"Indexed {result['topics']} health topics (MedlinePlus {result['date'] or 'unknown date'}) "
        f"into {result['path']} in {result['seconds']} s"
    )
    return 0
