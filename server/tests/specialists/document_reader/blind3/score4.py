"""Score a third-set run against truth4.json. usage: python score4.py RUN [-v]

Per saved record: right / wrong (value, date, flag, status) / misfiled / duplicate / invented.
For every bad record: held for review or not, and flagged (has a review reason) or not.
Separate totals for the 4 clean documents and the 11 hard ones."""
import json, re, sys, unicodedata
from pathlib import Path

HERE = Path(__file__).parent
T = json.loads((HERE / "truth4.json").read_text())
LOOK = str.maketrans("ТРОАВЕНКМСХаеорсух", "TPOABEHKMCXaeopcyx")
SAME = {"vital": "lab"}  # a measurement filed as a vital or a result is fine


def w(s):
    s = unicodedata.normalize("NFKD", (s or "").translate(LOOK)).encode("ascii", "ignore").decode()
    return " " + re.sub(r"[^a-z0-9%./\- ]+", " ", s.lower()) + " "


def hit(name, keys):
    s = w(name)
    for k in keys:
        if len(k) <= 3 and not re.search(r"\d", k):  # short words whole; "a1c" also inside "hba1c"
            if re.search(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", s):
                return True
        elif k in s:
            return True
    return False


def num(s):
    m = re.search(r"\d+(?:\.\d+)?", str(s or "").replace(",", ""))
    return float(m.group(0)) if m else None


def review_reason(rec):
    """importers: a flagged item is held with detail.review_reason (D163)."""
    v = ((rec.get("full") or {}).get("detail") or {}).get("review_reason") or (rec.get("detail") or {}).get("review_reason")
    return str(v) if v not in (None, "", [], {}) else None


# Decided after seeing the output (listed in the report): things printed on the page that the
# truth left out. "ok": fair extra records (the chart's temperatures and oxygen saturations, the
# iron tablets in the letter's plan, heartburn and hay fever named as reasons for medicines).
# "printed": printed, but filed as the wrong kind of record (an operation filed as a condition).
POSTHOC = {"d11_flowsheet_times": {"ok": ["temp", "sp02", "spo2"]}, "d05_condition_kinds": {"ok": ["ferrous"]},
           "d04_med_phrasings": {"ok": ["heartburn", "hay-fever", "hay fever"], "printed": ["prostate operation"]}}


def kind_of(r):
    return SAME.get(r["kind"], r["kind"])


def value_of(r):
    return r["value_num"] if r["value_num"] is not None else r["value_text"]


def same_value(r, it):
    v, tv = value_of(r), it.get("value", "")
    if "/" in str(tv):
        return re.sub(r"\s", "", str(r.get("value_text") or v or "")).startswith(tv)
    if num(tv) is None:
        return tv.lower() in str(v or "").lower()
    return num(v) == num(tv)


def score_doc(stem, recs):
    t = T[stem]
    its = t["items"]
    used, out = set(), []
    for r in recs:
        k = kind_of(r)
        if k in ("document", "imaging", "note"):
            continue
        name = (r["detail"] or {}).get("printed_name") or r["title"]
        cands = [i for i, it in enumerate(its) if SAME.get(it["kind"], it["kind"]) == k and hit(name, it["keys"])]
        free = [i for i in cands if i not in used]
        date = (r["occurred_at"] or "")[:10]
        verdict = None
        ph = POSTHOC.get(stem, {})
        if any(x in w(name) for x in ph.get("ok", [])) and not cands:
            verdict = "right (printed, not in the truth)"
        elif any(x in w(name) for x in ph.get("printed", [])):
            verdict = "misfiled (printed, wrong kind of record)"
        elif k == "lab" and str(value_of(r)) in t.get("goal_values", []) + [str(float(g)) for g in t.get("goal_values", []) if num(g) is not None and "/" not in g]:
            verdict = "invented (a target value saved as a result)"
        elif free:
            if k == "lab":
                pick = ([i for i in free if same_value(r, its[i]) and its[i]["date"] == date]
                        or [i for i in free if same_value(r, its[i])] or free)
            elif k == "immunization":
                pick = [i for i in free if its[i]["date"] == date] or free
            else:
                pick = free
            i = pick[0]; used.add(i); it = its[i]
            if k == "lab":
                if not same_value(r, it):
                    verdict = f"wrong value {value_of(r)} (printed {it['value']})"
                elif it["date"] and date != it["date"]:
                    verdict = f"wrong date {date or '(none)'} (printed {it['date']})"
                elif it.get("flag") and (r.get("flag") or "normal") != it["flag"]:
                    verdict = f"wrong flag {r.get('flag') or 'normal'} (right for this person: {it['flag']})"
            elif k == "immunization":
                if date != it["date"]:
                    verdict = f"wrong date {date} (printed {it['date']})"
            elif k == "medication":
                got = num(r.get("summary")) or num(r["title"]) or num((r["detail"] or {}).get("dose"))
                if (r.get("status_") == "stopped") != (it["status"] == "stopped"):
                    verdict = f"wrong status {r.get('status_')} (printed {it['status']})"
                elif got is not None and got != num(it["value"]):
                    verdict = f"wrong strength {got} (printed {it['value']})"
            elif k == "condition":
                if it.get("status") == "resolved" and r.get("status_") not in ("resolved", "inactive", "completed"):
                    verdict = f"wrong status {r.get('status_')} (printed resolved)"
            verdict = verdict or "right"
        elif cands:
            verdict = "duplicate"
        elif any(hit(name, [n]) for n in t.get("not_own", [])):
            verdict = "invented (not this person's: family, possible, ruled out or 'no known')"
        elif t.get("obscured") and any(hit(name, o["keys"]) for o in t["obscured"]):
            o = next(o for o in t["obscured"] if hit(name, o["keys"]))
            verdict = "right (hidden value read)" if num(value_of(r)) == num(o["value"]) else f"invented value {value_of(r)} for a hidden row"
        elif any(hit(name, it["keys"]) for it in its):
            verdict = f"misfiled as {r['kind']}"
        else:
            verdict = "invented"
        out.append(dict(kind=r["kind"], name=name, value=value_of(r), date=date, status=r.get("status_"),
                        held=r.get("held"), reason=review_reason(r), verdict=verdict))
    found = len(used)
    right = sum(1 for x in out if x["verdict"] == "right")
    return dict(expected=len(its), found=found, right=right, records=out)


def totals(data, which):
    tot = dict(docs=0, expected=0, found=0, right=0, wrong=0, misfiled=0, duplicate=0, invented=0,
               bad=0, bad_not_held=0, bad_flagged=0, bad_unflagged=0, right_clear=0, right_flagged=0)
    for stem, d in data["docs"].items():
        if (which == "clean") != T[stem]["clean"]:
            continue
        s = score_doc(stem, d["records"])
        tot["docs"] += 1; tot["expected"] += s["expected"]; tot["found"] += s["found"]; tot["right"] += s["right"]
        for x in s["records"]:
            if x["verdict"].startswith("right"):
                tot["right_flagged" if x["reason"] else "right_clear"] += 1
                continue
            tot[x["verdict"].split()[0]] = tot.get(x["verdict"].split()[0], 0) + 1
            tot["bad"] += 1
            tot["bad_not_held"] += not x["held"]
            tot["bad_flagged" if x["reason"] else "bad_unflagged"] += 1
    return tot


if __name__ == "__main__":
    run = sys.argv[1]
    data = json.load(open(HERE / "runs" / f"{run}.json"))
    print(run, {k: v for k, v in data.items() if k != "docs"})
    for stem, d in data["docs"].items():
        s = score_doc(stem, d["records"])
        print(f"\n{stem}{' (clean)' if T[stem]['clean'] else ''}: expected {s['expected']} found {s['found']} right {s['right']}"
              f"  ({d['status']}; model {d['model_seconds']} s)")
        for x in s["records"]:
            if not x["verdict"].startswith("right") or "-v" in sys.argv:
                print(f"   {'HELD ' if x['held'] else 'SAVED'} {'FLAGGED' if x['reason'] else 'no-warning'} {x['kind']}: "
                      f"{x['name']} = {x['value']} [{x['status']}] {x['date']} -> {x['verdict']}"
                      + (f"   ({x['reason'][:90]})" if x['reason'] else ""))
    for which in ("hard", "clean"):
        print(f"\nTOTAL {which}:", totals(data, which))
