"""Score a blind run's saved records against truth2.py.

Per saved record: right / wrong (value, strength, date or stopped-vs-active status) /
misfiled (printed item in the wrong kind) / duplicate / invented (matches nothing printed).
Every record that is not right is listed with whether it is held for review."""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from truth2 import DOCS as T

KEYS = {
    "Haemoglobin": ["haemoglobin", "hemoglobin", "hgb", "hb"], "Hemoglobin": ["haemoglobin", "hemoglobin", "hgb", "hb"],
    "Glucose (fasting)": ["glucose"], "Glucose": ["glucose"], "Creatinine": ["creatinine"],
    "Cholesterol": ["cholesterol"], "HbA1c": ["a1c", "hba1c", "hbaic", "glycated"], "eGFR": ["egfr", "gfr", "glomerular"],
    "Lead, blood": ["lead"], "Ferritin": ["ferritin"], "Specific gravity": ["specific gravity", "sg"],
    "pH": ["ph"], "Protein": ["protein"], "Ketones": ["ketone"], "Leukocyte esterase": ["leukocyte", "leucocyte"],
    "Nitrite": ["nitrite"], "TSH": ["tsh", "thyroid stimulating"], "Free T4": ["t4", "thyroxine"],
    "TPO antibodies": ["tpo", "peroxidase"], "Alkaline phosphatase": ["alkaline", "alp"], "Sodium": ["sodium"],
    "Potassium": ["potassium"], "Chloride": ["chloride"], "Bicarbonate": ["bicarbonate", "co2", "hco3"],
    "BUN": ["bun", "urea"],
    "Metoprolol succinate": ["metoprolol"],
    "DTaP": ["dtap", "diphtheria"], "IPV": ["ipv", "polio"], "MMR": ["mmr", "measles"],
    "Varicella": ["varicella", "chickenpox"], "Hepatitis A": ["hepatitis a", "hep a", "hepa"],
    "Td": ["td", "tetanus"], "Influenza": ["influenza", "flu"], "Hepatitis B": ["hepatitis b", "hep b", "hepb"],
    "Pneumococcal (PCV20)": ["pneumococcal", "pcv", "prevnar"], "Acute otitis media": ["otitis"],
}


_LOOKALIKE = str.maketrans("ТРОАВЕНКМСХаеорсух", "TPOABEHKMCXaeopcyx")  # Cyrillic letters OCR returns


def w(s): return " " + re.sub(r"[^a-z0-9%.\- ]+", " ", (s or "").translate(_LOOKALIKE).lower()) + " "


def match(name, truth):
    s = w(name)
    for k in KEYS.get(truth, [truth.lower().split()[0]]):
        if len(k) <= 3:
            if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", s):
                return True
        elif k in s:
            return True
    return False


def num(s):
    m = re.search(r"\d+(?:\.\d+)?", str(s or "").replace(",", ""))
    return float(m.group(0)) if m else None


def score_doc(stem, recs):
    t = T[stem]
    items = ([("lab", n, v) for n, v, u, r in t.get("labs", [])] +
             [("medication", n, (s, st)) for n, s, h, st in t.get("meds", [])] +
             [("condition", c, None) for c in t.get("conditions", [])] +
             [("immunization", n, d) for n, d in t.get("vaccines", [])])
    accept = t.get("accept", {})
    used, out = set(), []
    found = right = 0
    for r in recs:
        kind = r["kind"]
        if kind in ("document", "imaging", "note"):
            continue
        name = (r["detail"] or {}).get("printed_name") or r["title"]
        value = r["value_num"] if r["value_num"] is not None else r["value_text"]
        verdict = None
        cands = [i for i, it in enumerate(items) if it[0] == kind and match(name, it[1])]
        free = [i for i in cands if i not in used]
        if kind == "immunization" and free:
            date = (r["occurred_at"] or "")[:10]
            exact = [i for i in free if items[i][2] == date]
            i = (exact or free)[0]
            used.add(i); found += 1
            verdict = "right" if exact else f"wrong date {date} (printed {items[i][2]})"
        elif free:
            i = free[0]; used.add(i); found += 1
            _, tn, tv = items[i]
            if kind == "lab":
                ok = (num(value) == num(tv)) if num(tv) is not None else (str(value or "").strip().lower() == tv.lower())
                ok = ok or any(num(value) == num(a) for a in accept.get(tn, []))
                verdict = "right" if ok else f"wrong value {value} (printed {tv})"
            elif kind == "medication":
                strength, status = tv
                got = num(r.get("summary")) or num(r["title"]) or num((r["detail"] or {}).get("dose"))
                ok_s = got is None or got == num(strength) or any(got == num(a) for a in accept.get(tn, []))
                ok_st = (r.get("status_") == "stopped") == (status == "stopped")
                verdict = "right" if ok_s and ok_st else (
                    f"wrong status {r.get('status_')} (printed {status})" if not ok_st else f"wrong strength {got} (printed {strength})")
            else:
                verdict = "right"
        elif cands:
            verdict = "duplicate"
        elif any(match(name, it[1]) for it in items):
            verdict = "misfiled as " + kind
        else:
            verdict = "invented"
        right += verdict == "right"
        out.append(dict(kind=kind, name=name, value=value, status=r.get("status_"), held=r.get("held"), verdict=verdict))
    return dict(expected=len(items), found=found, right=right, records=out)


if __name__ == "__main__":
    run = sys.argv[1]
    data = json.load(open(HERE / "runs" / f"{run}.json"))
    tot = dict(expected=0, found=0, right=0, wrong=0, misfiled=0, duplicate=0, invented=0,
               bad_not_held=0, bad_held=0)
    print(run, {k: v for k, v in data.items() if k not in ("docs",)})
    for stem, d in data["docs"].items():
        s = score_doc(stem, d["records"])
        tot["expected"] += s["expected"]; tot["found"] += s["found"]; tot["right"] += s["right"]
        bad = [x for x in s["records"] if x["verdict"] != "right"]
        for x in bad:
            k = x["verdict"].split()[0]
            k = {"misfiled": "misfiled"}.get(k, k)
            tot[k] = tot.get(k, 0) + 1
            tot["bad_held" if x["held"] else "bad_not_held"] += 1
        print(f"\n{stem}: expected {s['expected']} found {s['found']} right {s['right']}  ({d['status']}; model {d['model_seconds']} s)")
        for x in bad:
            print(f"   {'HELD ' if x['held'] else 'SAVED'} {x['kind']}: {x['name']} = {x['value']} [{x['status']}] -> {x['verdict']}")
    print("\nTOTAL", tot)
