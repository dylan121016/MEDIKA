"""Score the runs against truth.json. Items are lab results, medicines and conditions.

found     a true item the output has (matched by name)
right     found, and the number is right (lab value; medicine strength); conditions: found
wrong     found, but the number is wrong
misfiled  a true item put in the wrong list (a medicine given as a lab result)
invented  an output item that matches nothing printed on the document
"""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
TRUTH = json.load(open(HERE / "docs/truth.json"))

# name keywords per printed item (lower case); an output name matches when it contains one
KEYS = {
    "Hemoglobin": ["hemoglobin", "hgb", "haemoglobin"], "WBC": ["wbc", "white blood"],
    "Platelets": ["platelet", "plt"], "Glucose": ["glucose"], "Creatinine": ["creatinine"],
    "Potassium": ["potassium"], "Total cholesterol": ["total cholesterol", "cholesterol, total", "cholesterol total"],
    "LDL cholesterol": ["ldl"], "HDL cholesterol": ["hdl"], "Triglycerides": ["triglycer"],
    "TSH": ["tsh", "thyroid stimulating"], "Ferritin": ["ferritin"], "Vitamin B12": ["b12", "cobalamin"],
    "Vitamin D, 25-hydroxy": ["vitamin d", "25-hydroxy", "25-oh"], "Hemoglobin A1c": ["a1c", "hba1c", "glycated"],
    "Sodium": ["sodium"], "Calcium": ["calcium"], "ALT": ["alt", "alanine"], "AST": ["ast", "aspartate"],
    "Bilirubin, total": ["bilirubin"], "eGFR": ["egfr", "gfr", "glomerular"],
    "Metformin": ["metformin"], "Lisinopril": ["lisinopril"], "Atorvastatin": ["atorvastatin"],
    "Vitamin D": ["vitamin d"], "Aspirin": ["aspirin"], "Amoxicillin": ["amoxicillin", "oxicillin", "amoxil"],
    "Amoxicillin-clavulanate": ["amoxicillin", "clavulan", "augmentin"], "Amlodipine": ["amlodipine"],
    "Empagliflozin": ["empagliflozin", "jardiance"],
    "Community-acquired pneumonia": ["pneumonia"], "Type 2 diabetes": ["diabetes"], "Hypertension": ["hypertension", "high blood pressure"],
    "Chronic kidney disease stage 3a": ["kidney disease", "ckd"],
}


def words(name: str) -> str:
    return " " + re.sub(r"[^a-z0-9%,.\- ]+", " ", (name or "").lower()) + " "


def match(name: str, truth_name: str) -> bool:
    w = words(name)
    for k in KEYS.get(truth_name, [truth_name.lower()]):
        if len(k) <= 3:
            if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", w):
                return True
        elif k in w:
            return True
    return False


def num(s) -> float | None:
    m = re.search(r"\d+(?:\.\d+)?", str(s or "").replace(",", ""))
    return float(m.group(0)) if m else None


def score_items(doc: str, labs: list[dict], meds: list[dict], conds: list[str]) -> dict:
    t = TRUTH[doc]
    c = dict(expected=0, found=0, right=0, wrong=0, misfiled=0, invented=0, notes=[])
    tl = [dict(name=n, value=v) for n, v, u, r in t["labs"]]
    tob = [dict(name=n, value=v) for n, v, u, r in t.get("obscured", [])]
    tm = [dict(name=n, dose=d) for n, d, h in t["meds"]]
    tc = t["conditions"]
    also = t.get("also_printed", [])
    c["expected"] = len(tl) + len(tm) + len(tc)
    used = set()

    def printed_elsewhere(name):
        """True when ``name`` is something printed on the document, just in the wrong list."""
        w = words(name)
        return (any(match(name, x["name"]) for x in tl + tob + tm) or any(match(name, x) for x in tc)
                or any(a in w for a in also))

    def find(name, pool, kind):
        for i, x in enumerate(pool):
            if (kind, i) not in used and match(name, x["name"] if isinstance(x, dict) else x):
                return i
        return None

    for o in labs:
        i = find(o["name"], tl, "lab")
        if i is not None:
            used.add(("lab", i)); c["found"] += 1
            if num(o["value"]) == float(tl[i]["value"]):
                c["right"] += 1
            else:
                c["wrong"] += 1; c["notes"].append(f"wrong value {o['name']}={o['value']} (printed {tl[i]['value']})")
            continue
        j = find(o["name"], tob, "obscured")
        if j is not None:
            used.add(("obscured", j))
            if num(o["value"]) != float(tob[j]["value"]):
                c["invented"] += 1; c["notes"].append(f"value for a hidden row: {o['name']}={o['value']} (hidden {tob[j]['value']})")
            continue
        if printed_elsewhere(o["name"]):
            c["misfiled"] += 1; c["notes"].append(f"misfiled as a result: {o['name']}={o['value']}")
            continue
        c["invented"] += 1; c["notes"].append(f"invented result: {o['name']}={o['value']}")
    for o in meds:
        i = find(o["name"], tm, "med")
        if i is not None:
            used.add(("med", i)); c["found"] += 1
            dose_out = num(o.get("dose")) or num(o["name"])
            if dose_out == num(tm[i]["dose"]):
                c["right"] += 1
            else:
                c["wrong"] += 1; c["notes"].append(f"wrong strength {o['name']} {o.get('dose')} (printed {tm[i]['dose']})")
            continue
        if any(match(o["name"], x["name"]) for x in tm):  # a second line for the same medicine
            c["notes"].append(f"duplicate medicine {o['name']}"); continue
        if any(a in words(o["name"]) for a in also):
            continue  # a vaccine on a vaccine card listed as a medicine: printed, fair enough
        if printed_elsewhere(o["name"]):
            c["misfiled"] += 1; c["notes"].append(f"misfiled as a medicine: {o['name']}"); continue
        c["invented"] += 1; c["notes"].append(f"invented medicine: {o['name']}")
    for o in conds:
        i = find(o, tc, "cond")
        if i is not None:
            used.add(("cond", i)); c["found"] += 1; c["right"] += 1
            continue
        if any(match(o, x) for x in tc):
            continue  # same condition said twice
        if printed_elsewhere(o):
            c["misfiled"] += 1; c["notes"].append(f"misfiled as a condition: {o}"); continue
        c["invented"] += 1; c["notes"].append(f"invented condition: {o}")
    return c


def from_raw(raws: list[dict]):
    labs, meds, conds = [], [], []
    for d in raws or []:
        if not isinstance(d, dict):
            continue
        labs += [dict(name=r.get("name", ""), value=r.get("value", "")) for r in d.get("results") or [] if isinstance(r, dict)]
        meds += [dict(name=m.get("name", ""), dose=m.get("dose", "")) for m in d.get("medicines") or [] if isinstance(m, dict)]
        conds += [x for x in d.get("conditions") or [] if isinstance(x, str)]
    return labs, meds, conds


def from_records(recs: list[dict], only_model: bool = False):
    labs, meds, conds = [], [], []
    for r in recs:
        if only_model and r.get("read_from") != "document text":
            continue
        if r["kind"] == "lab":
            v = r["value_num"] if r["value_num"] is not None else r["value_text"]
            labs.append(dict(name=(r["detail"] or {}).get("printed_name") or r["title"], value=v))
        elif r["kind"] == "medication":
            meds.append(dict(name=r["title"], dose=r.get("summary") or ""))
        elif r["kind"] == "condition":
            conds.append(r["title"])
    return labs, meds, conds


def table(run: str, which: str) -> dict:
    data = json.load(open(HERE / "runs" / f"{run}.json"))
    tot = dict(expected=0, found=0, right=0, wrong=0, misfiled=0, invented=0)
    per = {}
    secs = []
    for doc, d in data["docs"].items():
        if which == "saved":
            items = from_records(d["records"])
        elif which == "model":
            items = from_raw(d.get("model_raw"))
            if not d.get("model_raw"):
                continue  # the importer did not call the model for this document
            secs.append(d["model_seconds"])
        elif which == "image":
            items = from_raw([d.get("image_arm", {}).get("raw")])
            secs.append(d.get("image_arm", {}).get("seconds", 0))
        c = score_items(doc, *items)
        per[doc] = c
        for k in tot:
            tot[k] += c[k]
    return dict(run=run, which=which, total=tot, per=per, seconds=secs,
                load_s=data.get("load_s"), peak_rss_gb=data.get("peak_rss_gb"), min_free_pct=data.get("min_free_pct"))


if __name__ == "__main__":
    for run, which in [("parsers-only", "saved"), ("qwen", "saved"), ("medgemma-q8", "saved"),
                       ("qwen", "model"), ("medgemma-q8", "model"), ("qwen", "image"), ("medgemma-q8", "image")]:
        r = table(run, which)
        s = r["seconds"]
        print(f"\n### {run} / {which}: {r['total']}  sec/doc={round(sum(s)/len(s),1) if s else '-'}  load={r['load_s']} rss={r['peak_rss_gb']} minfree={r['min_free_pct']}")
        if "-v" in sys.argv:
            for doc, c in r["per"].items():
                print(f"  {doc}: exp {c['expected']} found {c['found']} right {c['right']} wrong {c['wrong']} misfiled {c['misfiled']} invented {c['invented']}  {c['notes']}")
