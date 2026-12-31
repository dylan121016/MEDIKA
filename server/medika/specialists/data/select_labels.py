"""Dev-time: scan the openFDA drug label export (https://open.fda.gov/data/downloads/,
drug/label, about 1.8 GB zipped) and pick the labels the medicine reference ships.

usage: uv run --all-extras python select_labels.py DUMPDIR medicine_ingredients.txt OUT.json
Then write medicine_labels.tsv from OUT.json with ``write_tsv`` (see docs/specialists.md §6).

Per ingredient and kind (prescription, OTC) one default label: the most common route, then
the most common oral solid form (tablet or capsule; never a liquid while tablets or capsules
exist), immediate release over extended release, a generic label over a branded one, then an
interactions section, the current (PLR) format, and the newest. Where an oral liquid is
common for that ingredient (children's medicines), its label is kept too, so a record that
says "oral suspension" gets the liquid's label (``liquid`` rows in the TSV)."""
import collections
import glob
import json
import sys
import zipfile

from medika.specialists import medicines as M
from medika.specialists.medicine_labels import forms_of

KEYS_RX = ["indications_and_usage", "drug_interactions", "adverse_reactions", "contraindications",
           "warnings_and_cautions", "pregnancy", "pediatric_use", "boxed_warning", "warnings", "precautions"]
KEYS_OTC = ["indications_and_usage", "warnings", "do_not_use", "ask_doctor", "ask_doctor_or_pharmacist",
            "stop_use", "pregnancy_or_breast_feeding", "purpose"]

def ingredient_of(subs, cache):
    """Set of substance names -> RxNorm ingredient key (single, or ' / ' joined)."""
    parts = []
    for s in subs:
        if s not in cache:
            n = M.normalise(s)
            cache[s] = n.ingredient if n else None
        if cache[s] is None:
            return None
        parts.append(cache[s])
    return " / ".join(sorted(set(parts)))


def scan(dump, wanted):
    cache = {}
    cands = collections.defaultdict(list)
    for f in sorted(glob.glob(dump + "/*.zip")):
        with zipfile.ZipFile(f) as z:
            data = json.load(z.open(z.namelist()[0]))
        for r in data["results"]:
            of = r.get("openfda") or {}
            subs = of.get("substance_name") or []
            if not subs:
                continue
            key = ingredient_of(subs, cache)
            if key not in wanted and key and " / " not in key and key.split()[0] in wanted:
                key = key.split()[0]  # "lithium carbonate" is its own RxNorm ingredient; file under lithium
            if key not in wanted:
                continue
            blob = json.dumps(r).lower()
            if "homeopathic" in blob or "hpus" in blob:
                continue  # homeopathic products are sold as OTC drugs; not what a family means
            pt = (of.get("product_type") or [""])[0]
            kind = {"HUMAN PRESCRIPTION DRUG": "rx", "HUMAN OTC DRUG": "otc"}.get(pt)
            if not kind:
                continue
            keys = KEYS_RX if kind == "rx" else KEYS_OTC
            present = [k for k in keys if "".join(r.get(k) or []).strip()]
            if kind == "otc" and not ({"warnings", "purpose", "indications_and_usage"} & set(present)):
                continue  # empty Drug Facts (seen on homeopathic products without the word)
            forms, er = forms_of(r)
            form = forms[0]
            brand = (of.get("brand_name") or [""])[0]
            generic = (of.get("generic_name") or [""])[0]
            app = (of.get("application_number") or [""])[0]
            cands[(key, kind)].append(dict(
                set_id=r["set_id"], effective_time=r.get("effective_time", ""), present=present,
                app=app, route=(of.get("route") or [""])[0], brand=brand, generic=generic,
                manufacturer=(of.get("manufacturer_name") or [""])[0], form=form, forms=forms, er=er,
                # a generic label: an ANDA, or its brand name is just the generic name
                is_generic=app.startswith("ANDA") or brand.lower().split(" ")[0] == generic.lower().split(" ")[0],
                size=sum(len(" ".join(r.get(k) or [])) for k in keys)))
        print(f, len(cands), file=sys.stderr, flush=True)
    return cands


def choose(cs, kind):
    """(default label, {form: extra label}) for one ingredient and kind."""
    top_route = collections.Counter(c["route"] for c in cs).most_common(1)[0][0]
    on_route = [c for c in cs if c["route"] == top_route]
    forms = collections.Counter(c["form"] for c in on_route)
    solids = [f for f in ("tablet", "capsule") if forms[f]]
    if top_route == "ORAL" and solids:
        want_form = max(solids, key=lambda f: forms[f])
    else:
        want_form = forms.most_common(1)[0][0]
    same = [c for c in on_route if c["form"] == want_form]
    ir_share = sum(not c["er"] for c in same) / len(same)

    def score(c):
        plr = "warnings_and_cautions" in c["present"]
        return (c["route"] == top_route, c["form"] == want_form,
                c["form"] != "liquid" or want_form == "liquid",
                (not c["er"]) if ir_share >= 0.3 else c["er"],
                c["is_generic"], "drug_interactions" in c["present"] or kind == "otc",
                plr, c["effective_time"][:4], len(c["present"]), c["effective_time"])

    best = max(cs, key=score)
    best = dict(best, candidates=len(cs), want_form=want_form)
    # Extra labels for the other forms families use (an auto-injector beside the vials, a nasal
    # spray beside the inhaler, a cream, eye drops, an insulin pen, an oral liquid for children):
    # one per form, when at least 3 labels of that form exist (oral forms: 5 and 10% of the labels).
    extras = {}
    covered = set(best.get("forms") or [best["form"]])
    counts = collections.Counter(c["form"] for c in cs)
    for f in CONSUMER_FORMS:
        if f in covered or counts[f] < 3:
            continue
        if f in ("liquid", "chewable", "capsule", "tablet") and (counts[f] < 5 or counts[f] < 0.1 * len(cs)):
            continue
        of_f = [c for c in cs if c["form"] == f]
        extras[f] = max(of_f, key=lambda c: (c["is_generic"], "drug_interactions" in c["present"] or kind == "otc",
                                             "warnings_and_cautions" in c["present"], c["effective_time"]))
        covered |= set(extras[f].get("forms") or [f])
    return best, extras


CONSUMER_FORMS = ("autoinjector", "pen", "inhaler", "nebuliser", "nasal", "eye", "topical", "patch", "liquid",
                  "chewable", "capsule", "tablet")


def write_tsv(chosen, path, date):
    rows = []
    for ing in sorted(chosen):
        for kind in ("rx", "otc"):
            slots = chosen[ing].get(kind, {})
            for slot, v in [("default", slots.get("default"))] + sorted((slots.get("extra") or {}).items()):
                if v:
                    rows.append("\t".join([ing, kind, v["set_id"], v["effective_time"], v["generic"],
                                           v["manufacturer"], ",".join(v.get("forms") or [v["form"]])
                                           + (" er" if v["er"] else ""), "default" if slot == "default" else "alt"]))
    hdr = (f"# openFDA drug labels per (RxNorm ingredient, prescription|otc). Chosen {date} from the openFDA\n"
           "# drug label export by data/select_labels.py: homeopathic and empty labels excluded; the default\n"
           "# label is the most common route and oral solid form, immediate release, generic, with an\n"
           "# interactions section, current format, newest; an 'alt' row is the label of another form\n"
           "# families use (auto-injector, pen, inhaler, nasal spray, eye drops, cream, patch, oral liquid).\n"
           "# Columns: ingredient, kind, set_id, effective_time, generic name, labeler, forms, default|alt.\n")
    open(path, "w").write(hdr + "\n".join(rows) + "\n")
    return len(rows)


if __name__ == "__main__":
    dump, ing_file, out = sys.argv[1:4]
    wanted = {line.strip() for line in open(ing_file) if line.strip()}
    cands = scan(dump, wanted)
    json.dump({f"{k}\t{kind}": v for (k, kind), v in cands.items()}, open(out + ".candidates.json", "w"))
    chosen = {}
    for (key, kind), cs in cands.items():
        best, extras = choose(cs, kind)
        chosen.setdefault(key, {})[kind] = {"default": best, "extra": extras}
    json.dump(chosen, open(out, "w"), indent=1)
    missing = sorted(wanted - set(chosen))
    print("ingredients with a label:", len(chosen), "missing:", len(missing), missing)
