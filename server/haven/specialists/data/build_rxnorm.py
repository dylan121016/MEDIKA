"""Build rxnorm_names.tsv from the RxNorm Current Prescribable Content (public domain,
no licence needed: https://www.nlm.nih.gov/research/umls/rxnorm/docs/prescribe.html).

usage: python build_rxnorm.py path/to/RxNorm_full_prescribe_MMDDYYYY/rrf  OUT.tsv

Output, one row per lower-cased name: name, ingredient name, ingredient RxCUI, tty.
Ingredients (IN, PIN), multi-ingredients (MIN) and brand names (BN) only; a brand maps to
its ingredient(s) through RXNREL "tradename_of". Brands with several ingredients map to the
MIN when one exists, else to the ingredients joined with " / ".
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

rrf, out = Path(sys.argv[1]), Path(sys.argv[2])
name, tty = {}, {}
for row in csv.reader(open(rrf / "RXNCONSO.RRF", encoding="utf-8"), delimiter="|"):
    cui, sab, t, s = row[0], row[11], row[12], row[14]
    if sab == "RXNORM" and t in ("IN", "PIN", "MIN", "BN") and row[16] != "Y":  # SUPPRESS
        name[cui], tty[cui] = s, t
ing_of = defaultdict(set)  # brand cui -> ingredient cuis
pin_of = {}  # precise ingredient -> base ingredient
for row in csv.reader(open(rrf / "RXNREL.RRF", encoding="utf-8"), delimiter="|"):
    c1, rel, c2, rela = row[0], row[3], row[4], row[7]
    # RXNREL reads "c2 <rela> c1": rela tradename_of means c2 is the brand of ingredient c1
    if rela == "tradename_of" and tty.get(c2) == "BN" and tty.get(c1) in ("IN", "MIN"):
        ing_of[c2].add(c1)
    if rela == "form_of" and tty.get(c2) == "PIN" and tty.get(c1) == "IN":
        pin_of[c2] = c1
rows = {}
for cui, t in tty.items():
    key = name[cui].lower()
    if t in ("IN", "MIN"):
        rows[key] = (key, name[cui].lower(), cui, t)
    elif t == "PIN":
        base = pin_of.get(cui, cui)
        rows.setdefault(key, (key, name[base].lower(), base, t))
    elif t == "BN" and ing_of.get(cui):
        ings = sorted(ing_of[cui], key=lambda c: (tty[c] != "MIN", name[c]))
        if tty[ings[0]] == "MIN":
            target = ings[0]
            rows.setdefault(key, (key, name[target].lower(), target, t))
        else:
            # several ingredients and no MIN concept: no single code to give
            code = ings[0] if len(ings) == 1 else ""
            rows.setdefault(key, (key, " / ".join(name[c].lower() for c in ings), code, t))
with open(out, "w", encoding="utf-8") as f:
    f.write("# RxNorm Current Prescribable Content, U.S. National Library of Medicine (public domain).\n")
    for r in sorted(rows.values()):
        f.write("\t".join(r) + "\n")
print(len(rows), "names")
