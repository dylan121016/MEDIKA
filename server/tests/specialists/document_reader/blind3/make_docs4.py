"""Render the third blind set from truth4.json (Pillow only). usage: python make_docs4.py OUTDIR"""
import json, random, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

HERE = Path(__file__).parent
TR = json.loads((HERE / "truth4.json").read_text())
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
SUP, SYS = "/System/Library/Fonts/Supplemental/", "/System/Library/Fonts/"


def F(path, size, index=0): return ImageFont.truetype(path, size, index=index)
def FUT(s): return F(SUP + "Futura.ttc", s)
def FUTB(s): return F(SUP + "Futura.ttc", s, 2)
def GILL(s): return F(SUP + "GillSans.ttc", s)
def GILLB(s): return F(SUP + "GillSans.ttc", s, 1)
def BASK(s): return F(SUP + "Baskerville.ttc", s)
def BASKB(s): return F(SUP + "Baskerville.ttc", s, 1)
def OPT(s): return F(SYS + "Optima.ttc", s)
def OPTB(s): return F(SYS + "Optima.ttc", s, 1)
def AVN(s): return F(SYS + "Avenir Next.ttc", s)
def AVNB(s): return F(SYS + "Avenir Next.ttc", s, 2)
def MENLO(s): return F(SYS + "Menlo.ttc", s)
def ROCK(s): return F(SUP + "Rockwell.ttc", s)
def HAND(s): return F(SUP + "Bradley Hand Bold.ttf", s)
def HAND2(s): return F(SYS + "Noteworthy.ttc", s)


def page(w, h, bg=(255, 255, 255)):
    im = Image.new("RGB", (w, h), bg); return im, ImageDraw.Draw(im)


def T(d, xy, s, f, fill=(25, 25, 25)): d.text(xy, s, font=f, fill=fill)


def photo(im, r, angle=0.0, contrast=1.0, bright=1.0, blur=0.0, noise=0, bg=(70, 65, 60), size=None):
    im = ImageEnhance.Contrast(im).enhance(contrast); im = ImageEnhance.Brightness(im).enhance(bright)
    im = im.rotate(angle, expand=True, fillcolor=bg, resample=Image.BICUBIC)
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
    if size: im = im.resize(size)
    if noise:
        px = im.load(); w, h = im.size
        for _ in range(noise):
            x, y = r.randrange(w), r.randrange(h); v = r.randint(-30, 30)
            px[x, y] = tuple(max(0, min(255, c + v)) for c in px[x, y])
    return im


def us(s): y, m, d = s.split("-"); return f"{m}/{d}/{y}"
def eu(s): y, m, d = s.split("-"); return f"{d}/{m}/{y}"
def items(name): return TR[name]["items"]
def who(name): return TR[name]["member"]


def d01(n, r):
    im, d = page(1700, 1300, (250, 250, 247))
    T(d, (60, 50), "Fjordside Diabetes Centre - Your numbers over time", FUTB(44))
    T(d, (60, 120), f"{who(n)[0]}   born 11 Feb 1956", FUT(30))
    cols = [60, 430, 700, 980]
    for i, h in enumerate(["Date", "HbA1c (%)", "LDL (mg/dL)", "eGFR (mL/min)"]): T(d, (cols[i], 210), h, FUTB(32))
    dates = sorted({it["date"] for it in items(n)})
    y = 280
    for dt in dates:
        row = {it["name"]: it["value"] for it in items(n) if it["date"] == dt}
        y_, m_, d_ = dt.split("-")
        label = f"{int(d_)} {['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][int(m_) - 1]} {y_}"
        for i, v in enumerate([label, row["HbA1c"], row["LDL cholesterol"], row["eGFR"]]): T(d, (cols[i], y), v, FUT(32))
        y += 70
    T(d, (60, y + 30), "Targets: HbA1c under 7.0, LDL under 100.", FUT(26))
    photo(im, r, angle=1.2, contrast=0.85, blur=0.7, noise=20000, size=(1600, 1224)).save(OUT / f"{n}.jpg", quality=64)


def d02(n, r):
    im, d = page(1400, 1500, (252, 250, 236))
    for yy in range(160, 1500, 90): d.line((40, yy, 1360, yy), fill=(185, 205, 225), width=2)
    T(d, (60, 50), "Sugar diary - fasting, before breakfast", HAND(48), (35, 35, 120))
    days = {"2026-11-03": "Tue 3 Nov", "2026-11-04": "Wed 4 Nov", "2026-11-05": "Thu 5 Nov", "2026-11-06": "Fri 6 Nov"}
    y = 175
    for it in items(n):
        T(d, (70 + r.randint(-6, 6), y), f"{days[it['date']]}   -   {it['value']} mg/dL", HAND(46), (35, 35, 120)); y += 180
    T(d, (70, y), "Sat - forgot!", HAND(40), (35, 35, 120))
    photo(im, r, angle=-3.5, contrast=0.85, blur=0.6, noise=20000, size=(1300, 1393)).save(OUT / f"{n}.jpg", quality=62)


def d03(n, r):
    im, d = page(1700, 1700)
    T(d, (60, 50), "Kestrel Paediatrics - Laboratory report", GILLB(48))
    T(d, (60, 120), f"Patient: Ilya Morozov   Sex: M   DOB {us(who(n)[1])} (9 years)   Collected 11/16/2026", GILL(30))
    T(d, (60, 210), "RESULTS", GILLB(34))
    y = 270
    units = {"Hemoglobin": "g/dL", "Ferritin": "ng/mL", "Creatinine": "mg/dL"}
    for it in items(n):
        T(d, (80, y), it["name"], GILL(34)); T(d, (600, y), it["value"], GILLB(34)); T(d, (800, y), units[it["name"]], GILL(32)); y += 64
    T(d, (60, y + 50), "REFERENCE INTERVALS", GILLB(34)); y += 120
    cols = [80, 520, 820, 1120]
    for i, h in enumerate(["", "Men", "Women", "Children under 12"]): T(d, (cols[i], y), h, GILLB(30))
    y += 56
    for row in [("Hemoglobin", "13.5-17.5", "12.0-15.5", "11.5-14.5"), ("Ferritin", "24-336", "11-307", "7-140"),
                ("Creatinine", "0.74-1.35", "0.59-1.04", "0.3-0.7")]:
        for i, v in enumerate(row): T(d, (cols[i], y), v, GILL(30))
        y += 54
    photo(im, r, angle=-2, contrast=0.8, blur=0.8, noise=25000, size=(1600, 1600)).save(OUT / f"{n}.jpg", quality=62)


def d04(n, r):
    im, d = page(1700, 2000)
    T(d, (70, 60), "Elmbridge Surgery", BASKB(48))
    T(d, (70, 130), "Medicines review - 25 November 2026", BASK(34))
    T(d, (70, 190), f"Dear Mrs Okonkwo (date of birth {eu(who(n)[1])}),", BASK(32))
    lines = ["Thank you for coming in. Here is where we have got to with your medicines:", "",
             "Simvastatin 20 mg at night: discontinued in October because of the muscle aches.",
             "Omeprazole 20 mg: only on the days your heartburn flares up.",
             "Tamsulosin 0.4 mg: no longer required now the prostate operation is done.",
             "Bisoprolol 2.5 mg each morning: please carry on as before.",
             "Cetirizine 10 mg: in the hay-fever season, as you need it.",
             "Warfarin 5 mg daily: pause it for 5 days before your colonoscopy on",
             "    14 December, then restart the evening after.", "",
             "Best wishes,", "Dr Imogen Varga"]
    y = 270
    for s in lines: T(d, (70, y), s, BASK(31)); y += 56
    im.convert("L").rotate(-0.5, fillcolor=255).filter(ImageFilter.GaussianBlur(0.5)).save(OUT / f"{n}.pdf", resolution=200)


def d05(n, r):
    im, d = page(1700, 1900)
    T(d, (70, 60), "Gastroenterology Clinic - Westmere Hospital", OPTB(44))
    T(d, (70, 130), f"Re: Saoirse Mulvany, DOB {eu(who(n)[1])}.  Seen 17/11/2026.", OPT(30))
    lines = ["Impression: iron-deficiency anaemia, most likely dietary.",
             "Coeliac serology has been sent; coeliac disease remains a possibility",
             "until the result is back.",
             "Background: appendicectomy in 2004; asthma as a child, which resolved",
             "in her teens and needs no treatment.",
             "Family: her mother and sister both have hypothyroidism.",
             "The picture is not in keeping with inflammatory bowel disease.",
             "", "Plan: ferrous fumarate 210 mg twice daily; review in 3 months."]
    y = 230
    for s in lines: T(d, (70, y), s, OPT(32)); y += 58
    photo(im, r, angle=1.5, contrast=0.85, blur=0.7, noise=20000, size=(1600, 1788)).save(OUT / f"{n}.jpg", quality=64)


def d06(n, r):
    im, d = page(1700, 1100, (245, 248, 252))
    T(d, (60, 40), "ALLERGIES & INTOLERANCES", AVNB(46), (150, 30, 40))
    T(d, (60, 115), f"{who(n)[0]}   {us(who(n)[1])}   Reviewed 11/02/2026", AVN(30))
    cols = [60, 600, 1100]
    for i, h in enumerate(["Substance", "Reaction", "Type"]): T(d, (cols[i], 200), h, AVNB(32))
    rows = [("Amoxicillin", "Rash (2019)", "Allergy"), ("Codeine", "Vomiting", "Intolerance"),
            ("Peanuts", "Lip swelling", "Allergy"), ("Adhesive tape", "Blisters", "Sensitivity")]
    y = 260
    for row in rows:
        d.line((60, y - 10, 1640, y - 10), fill=(190, 200, 215), width=2)
        for i, v in enumerate(row): T(d, (cols[i], y), v, AVN(32))
        y += 70
    T(d, (60, y + 30), "No known latex allergy.  Tolerates cephalosporins.", AVN(30))
    im.save(OUT / f"{n}.png")


def d07(n, r):
    im, d = page(1800, 1300)
    T(d, (60, 50), "Northfield Pathology - Thyroid & vitamins", ROCK(44))
    T(d, (60, 120), f"GROOT, Annelise   {us(who(n)[1])}   Collected 11/04/2026", ROCK(30))
    rows = [("TSH", "2.3", "mIU/L", "0.4 - 4.0"), ("Free T4", "1.2", "ng/dL", "0.8 - 1.8"),
            ("Vitamin B12", "412", "pg/mL", "232 - 1245"), ("Folate", "9.8", "ng/mL", "> 5.9")]
    y = 220; b12y = None
    for nm, v, u, rg in rows:
        if nm == "Vitamin B12": b12y = y
        for s, x in ((nm, 60), (v, 700), (u, 1050), (rg, 1400)): T(d, (x, y), s, ROCK(34))
        y += 70
    note = Image.new("RGB", (250, 62), (250, 236, 120)); nd = ImageDraw.Draw(note)
    nd.text((12, 8), "call Dr re: meds", font=HAND2(30), fill=(40, 40, 40))
    im.paste(note, (660, b12y - 8))
    im = photo(im, r, angle=-1.5, contrast=0.85, blur=0.8, noise=25000, size=(1700, 1228))
    im.crop((0, 0, 1240, 1228)).save(OUT / f"{n}.jpg", quality=62)  # right edge cut: the ranges are lost


def d08(n, r):
    im, d = page(1700, 1300, (247, 252, 248))
    T(d, (60, 50), "Your diabetes check-up", AVNB(48), (20, 90, 60))
    T(d, (60, 125), f"{who(n)[0]}   {us(who(n)[1])}   Checked on 11/20/2026", AVN(30))
    cols = [60, 600, 900, 1200]
    for i, h in enumerate(["", "Your result", "Your target", ""]): T(d, (cols[i], 220), h, AVNB(32))
    rows = [("HbA1c (%)", "7.6", "under 7.0"), ("Blood pressure (mmHg)", "138/84", "under 130/80"),
            ("LDL cholesterol (mg/dL)", "96", "under 70"), ("Weight (kg)", "92", "85")]
    y = 290
    for nm, v, g in rows:
        d.rounded_rectangle((40, y - 15, 1660, y + 60), 14, fill=(255, 255, 255), outline=(200, 225, 210), width=2)
        for s, x in ((nm, 60), (v, 600), (g, 900)): T(d, (x, y), s, AVN(32))
        y += 100
    T(d, (60, y + 30), "Bring this card to your next visit.", AVN(28))
    im.save(OUT / f"{n}.png")


def d09(n, r):
    im, d = page(1700, 1400)
    T(d, (60, 50), "Mercy Ashford Medical Clinic", BASKB(50), (60, 30, 90))
    T(d, (60, 120), "Grace Lyman, NP  -  Nutrition & Metabolic Service", BASK(32))
    T(d, (60, 200), f"Patient: Julian Ashford     DOB: {us(who(n)[1])}     Drawn: 11/09/2026", BASK(32))
    y = 290
    for nm, v, u, rg in [("Vitamin D, 25-OH", "21", "ng/mL", "30-100"), ("Magnesium", "1.9", "mg/dL", "1.7-2.2")]:
        for s, x in ((nm, 60), (v, 640), (u, 840), (rg, 1100)): T(d, (x, y), s, BASK(34))
        y += 66
    T(d, (60, y + 40), "Results reviewed by Grace Lyman, NP.", BASK(30))
    photo(im, r, angle=0.8, contrast=0.9, blur=0.6, noise=15000, size=(1600, 1318)).save(OUT / f"{n}.jpg", quality=66)


def d10(n, r):
    im, d = page(1700, 1800)
    T(d, (70, 60), "Lakeview Imaging", GILLB(46))
    T(d, (70, 130), f"Henrietta Vos   DOB {us(who(n)[1])}   Exams 11/10/2026", GILL(30))
    lines = ["X-RAY LUMBAR SPINE, 2 VIEWS", "Findings: No evidence of fracture or listhesis. Mild degenerative",
             "changes at L4-5 with disc space narrowing.", "",
             "ULTRASOUND KIDNEYS", "Findings: Incidental 4 mm simple cyst in the left kidney, likely benign.",
             "No hydronephrosis. No suspicious mass.", "",
             "IMPRESSION: Mild lumbar degenerative changes. Small simple renal cyst; no follow-up needed."]
    y = 230
    for s in lines: T(d, (70, y), s, GILLB(32) if s.isupper() or s.startswith("IMPRESSION") else GILL(32)); y += 56
    im.convert("L").rotate(0.4, fillcolor=255).filter(ImageFilter.GaussianBlur(0.5)).save(OUT / f"{n}.pdf", resolution=200)


def d11(n, r):
    im, d = page(1800, 1100, (250, 250, 250))
    T(d, (60, 40), "WARD 7B  -  OBSERVATIONS", MENLO(40))
    T(d, (60, 100), f"AL-AMIN, RASHID   {us(who(n)[1])}   Date: 18 Nov 2026", MENLO(30))
    cols = [60, 330, 640, 880, 1120, 1400]
    for i, h in enumerate(["Time", "BP", "HR", "Temp", "SpO2", "Initials"]): T(d, (cols[i], 190), h, MENLO(30))
    rows = [("08:00", "150/90", "88", "37.2", "96%", "KD"), ("12:00", "142/86", "", "", "97%", "KD"), ("16:00", "136/80", "", "36.9", "", "PL")]
    y = 250
    for row in rows:
        d.line((60, y - 10, 1740, y - 10), fill=(160, 160, 160), width=2)
        for i, v in enumerate(row): T(d, (cols[i], y), v, HAND2(38) if i else MENLO(30), (20, 20, 100) if i else (25, 25, 25))
        y += 90
    photo(im, r, angle=-2.5, contrast=0.8, blur=0.8, noise=25000, size=(1700, 1039)).save(OUT / f"{n}.jpg", quality=62)


def e01(n, r):
    im, d = page(1700, 1300)
    T(d, (60, 50), "Harbourview Laboratories", AVNB(46))
    T(d, (60, 120), f"Penelope Rask   F   {us(who(n)[1])}   Collected 11/24/2026", AVN(30))
    rows = [("WBC", "6.1", "x10^9/L", "4.0-11.0"), ("Hemoglobin", "14.2", "g/dL", "12.0-15.5"), ("Platelets", "245", "x10^9/L", "150-400"),
            ("MCV", "88", "fL", "80-100"), ("Neutrophils", "3.4", "x10^9/L", "1.8-7.7")]
    for i, h in enumerate(["Test", "Result", "Units", "Reference"]): T(d, ([60, 600, 820, 1100][i], 210), h, AVNB(32))
    y = 275
    for row in rows:
        for i, v in enumerate(row): T(d, ([60, 600, 820, 1100][i], y), v, AVN(32))
        y += 62
    im.save(OUT / f"{n}.png")


def e02(n, r):
    im, d = page(1500, 700)
    T(d, (50, 40), "CORNERSTONE PHARMACY   (555) 014-2290", AVNB(36))
    T(d, (50, 110), "Rx 7731042     Date filled: 11/21/2026", AVN(32))
    T(d, (50, 170), "OSCAR BELLWEATHER", AVNB(40))
    T(d, (50, 250), "METFORMIN 500 MG TABLET", AVNB(48))
    T(d, (50, 330), "Take 1 tablet by mouth twice daily with meals", AVN(36))
    T(d, (50, 410), "Qty: 60    Refills: 5    Dr. P. Ansah", AVN(32))
    im.save(OUT / f"{n}.png")


def e03(n, r):
    im, d = page(1700, 1600)
    T(d, (60, 50), "After Visit Summary - Birchwood Family Medicine", AVNB(42))
    T(d, (60, 120), f"Ingrid Solberg   DOB {us(who(n)[1])}   Visit 11/26/2026   Dr. Leon Marsh", AVN(30))
    blocks = [("Today's blood pressure", ["128/78 mmHg"]), ("Your health conditions", ["Type 2 diabetes", "Hypertension"]),
              ("Your medicines", ["Lisinopril 10 mg once daily", "Metformin 1000 mg twice daily with meals"]),
              ("Allergies", ["Penicillin (hives)"])]
    y = 220
    for h, ls in blocks:
        T(d, (60, y), h, AVNB(34)); y += 58
        for s in ls: T(d, (90, y), s, AVN(32)); y += 52
        y += 30
    im.save(OUT / f"{n}.png")


def e04(n, r):
    im, d = page(1700, 1100)
    T(d, (60, 50), "Immunization History", AVNB(46))
    T(d, (60, 120), f"Wendell Okafor   DOB {us(who(n)[1])}   Printed 11/30/2026", AVN(30))
    for i, h in enumerate(["Vaccine", "Date given", "Site"]): T(d, ([60, 700, 1050][i], 210), h, AVNB(32))
    y = 275
    for it in items(n):
        for i, v in enumerate([it["name"], us(it["date"]), "Birchwood Family Medicine"]): T(d, ([60, 700, 1050][i], y), v, AVN(32))
        y += 62
    im.save(OUT / f"{n}.png")


for fn in (d01, d02, d03, d04, d05, d06, d07, d08, d09, d10, d11, e01, e02, e03, e04):
    name = next(k for k in TR if k.startswith(fn.__name__ + "_"))
    fn(name, random.Random(name))
print(sorted(p.name for p in OUT.iterdir()))
