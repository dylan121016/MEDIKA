"""Generate the companion's offline glossary from MEDIKA's own lab table."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "server"))

from medika.knowledge.guides import BY_KEY, CHECKED  # noqa: E402
from medika.knowledge.labs import LABS  # noqa: E402


def glossary():
    rows = []
    for lab in LABS:
        if lab.kind != "lab":
            continue
        names = sorted(set(lab.synonyms) | {lab.name})
        what = ". ".join(s[0].upper() + s[1:] for s in lab.what.split("; ") if s)
        entry = dict(title=lab.name, names=names, codes=lab.loinc, what=what)
        if guide := BY_KEY.get(lab.key):
            entry["guide"] = dict(title=guide.title, insight=guide.insight, question=guide.question,
                                  detail=guide.detail, url=guide.url, checked=CHECKED)
        rows.append(entry)
    return "".join(["[\n", ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in rows), "\n]\n"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    target = HERE / "MEDIKA" / "LabGlossary.json"
    content = glossary()
    if parser.parse_args().check:
        if target.read_text(encoding="utf-8") != content:
            sys.exit("Regenerate LabGlossary.json with python companion/glossary.py")
    else:
        target.write_text(content, encoding="utf-8")
