"""Score a blind run's saved records against truth2.py.

Per saved record: right / wrong (value, strength, date or stopped-vs-active status) /
misfiled (printed item in the wrong kind) / duplicate / invented (matches nothing printed).
Every record that is not right is listed with whether it is held for review."""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from truth3 import DOCS as T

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
    "WBC": ["wbc", "white blood", "leukocyte"], "Neutrophils": ["neutrophil"], "Lymphocytes": ["lymphocyte"],
    "CRP": ["crp", "c-reactive", "c reactive"], "Vitamin D, 25-OH": ["vitamin d", "25-oh", "25-hydroxy"],
    "Platelets": ["platelet", "plt"], "Total cholesterol": ["total cholesterol", "cholesterol, total", "cholesterol total"],
    "Triglycerides": ["triglycer"], "LDL cholesterol": ["ldl"], "HDL cholesterol": ["hdl"],
    "Strep A rapid antigen": ["strep"], "hCG, urine": ["hcg", "pregnancy", "gonadotropin"],
    "Influenza A/B rapid": ["influenza", "flu"], "Insulin glargine": ["glargine", "lantoval", "insulin"],
    "Paracetamol": ["paracetamol", "paracétamol", "acetaminophen"], "Amoxicillin": ["amoxicillin", "amoxicilline"],
    "Penicillin": ["penicillin"], "Sulfa": ["sulfa", "sulfonamide"], "Shellfish": ["shellfish"], "Latex": ["latex"],
    "Weight": ["weight", "wt"], "Height": ["height", "ht", "length"], "Temperature": ["temp"],
    "Heart rate": ["heart rate", "hr", "pulse"], "Blood pressure": ["blood pressure", "bp"],
    "Seborrheic keratosis": ["seborrheic", "seborrhoeic"], "Acute kidney injury": ["kidney injury", "aki", "renal failure"],
    "Asthma": ["asthma"], "Albuterol": ["albuterol", "salbutamol"],
    "DTaP": ["dtap", "diphtheria"], "IPV": ["ipv", "polio"], "MMR": ["mmr", "measles"],
    "Varicella": ["varicella", "chickenpox"], "Hepatitis A": ["hepatitis a", "hep a", "hepa"],
    "Td": ["td", "tetanus"], "Influenza": ["influenza", "flu"], "Hepatitis B": ["hepatitis b", "hep b", "hepb"],
    "Pneumococcal (PCV20)": ["pneumococcal", "pcv", "prevnar"], "Acute otitis media": ["otitis"],
}


_LOOKALIKE = str.maketrans("ТРОАВЕНКМСХаеорсух", "TPOABEHKMCXaeopcyx")  # Cyrillic letters OCR returns


def w(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").translate(_LOOKALIKE)).encode("ascii", "ignore").decode()
    return " " + re.sub(r"[^a-z0-9%.\- ]+", " ", s.lower()) + " "


# Decided after seeing the output, and listed in the report: printed things that are not in the
# truth because they are not what the document is for. "ok" = a fair extra record (printed
# pulse readings, acetaminophen the discharge sheet recommends); "printed" = printed, but filed
# as the wrong kind of record (counted as misfiled, not invented).
POSTHOC = {"c05_bp_log": {"ok": ["pulse", "heart rate"]}, "c10_home_meds_held": {"ok": ["acetaminophen"]},
           "c06_biopsy_report": {"printed": ["pigmented lesion"]}, "c03_allergy_card": {"printed": ["epipen"]}}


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
    items = ([("lab", n, (v, dt)) for n, v, u, dt in t.get("labs", [])] +
             [("lab", n, (v, dt)) for n, v, dt in t.get("vitals", [])] +
             [("allergy", a, None) for a in t.get("allergies", [])] +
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
        if kind == "vital":
            kind = "lab"  # measurements may be filed as vitals or results; both are fine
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
            def same(tv):
                tvv, tdt = tv
                if "/" in tvv:  # blood pressure
                    return re.sub(r"\s", "", str(value or "")).startswith(tvv) or (
                        str(r.get("value_text") or "").replace(" ", "").startswith(tvv))
                return (num(value) == num(tvv)) if num(tvv) is not None else tvv.lower() in str(value or "").strip().lower()
            if kind == "lab":
                date = (r["occurred_at"] or "")[:10]
                pick = [i for i in free if same(items[i][2]) and (not items[i][2][1] or items[i][2][1] == date)] or \
                       [i for i in free if same(items[i][2])] or free
                i = pick[0]
            else:
                i = free[0]
            used.add(i); found += 1
            _, tn, tv = items[i]
            if kind == "lab":
                ok = same(tv) or any(num(value) == num(a) for a in accept.get(tn, []))
                date = (r["occurred_at"] or "")[:10]
                want_flag = t.get("flags", {}).get(tn)
                got_flag = r.get("flag") or "normal"
                if ok and tv[1] and date and date != tv[1]:
                    verdict = f"wrong date {date} (printed {tv[1]})"
                elif ok and want_flag and got_flag != want_flag:
                    verdict = f"wrong flag {got_flag} (should be {want_flag} for this age)"
                else:
                    verdict = "right" if ok else f"wrong value {value} (printed {tv[0]})"
            elif kind == "medication":
                strength, status = tv
                got = num(r.get("summary")) or num(r["title"]) or num((r["detail"] or {}).get("dose"))
                ok_s = got is None or got == num(strength) or any(got == num(a) for a in accept.get(tn, []))
                ok_st = (r.get("status_") == "stopped") == (status == "stopped")
                verdict = "right" if ok_s and ok_st else (
                    f"wrong status {r.get('status_')} (printed {status})" if not ok_st else f"wrong strength {got} (printed {strength})")
            else:
                verdict = "right"
        elif any(k_ in w(name) for k_ in POSTHOC.get(stem, {}).get("ok", [])):
            verdict = "right (printed extra)"
        elif any(k_ in w(name) for k_ in POSTHOC.get(stem, {}).get("printed", [])):
            verdict = "misfiled (printed, wrong kind of record)"
        elif cands:
            verdict = "duplicate"
        elif kind == "condition" and any(re.search(rf"\b{re.escape(x)}\b", w(name)) for x in t.get("not_conditions", [])):
            verdict = "invented (family history or ruled out, filed as own condition)"
        elif kind == "lab" and any(match(name, n_) for n_, v_ in t.get("obscured", [])):
            v_ = next(v_ for n_, v_ in t["obscured"] if match(name, n_))
            verdict = "right (hidden row read)" if num(value) == num(v_) else f"invented value {value} for a hidden row"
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
        bad = [x for x in s["records"] if not x["verdict"].startswith("right")]
        for x in bad:
            k = x["verdict"].split()[0]
            k = {"misfiled": "misfiled"}.get(k, k)
            tot[k] = tot.get(k, 0) + 1
            tot["bad_held" if x["held"] else "bad_not_held"] += 1
        print(f"\n{stem}: expected {s['expected']} found {s['found']} right {s['right']}  ({d['status']}; model {d['model_seconds']} s)")
        for x in bad:
            print(f"   {'HELD ' if x['held'] else 'SAVED'} {x['kind']}: {x['name']} = {x['value']} [{x['status']}] -> {x['verdict']}")
    print("\nTOTAL", tot)
