"""Render the 12 blind documents from truth2.py (Pillow only). usage: python make_docs2.py OUTDIR"""
import json, math, random, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).parent))
from truth2 import DOCS

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
SUP = "/System/Library/Fonts/Supplemental/"
def F(name, size): return ImageFont.truetype(SUP + name, size)
HAND = "/System/Library/Fonts/Noteworthy.ttc"
MARK = "/System/Library/Fonts/MarkerFelt.ttc"
GEORGIA, VERD, VERDB = "Georgia.ttf", "Verdana.ttf", "Verdana Bold.ttf"
TAHOMA, TAHB = "Tahoma.ttf", "Tahoma Bold.ttf"


def rng(key):
    return random.Random(key)  # per-document randomness, so one change never moves another


def page(w=1700, h=2200, bg=(255, 255, 255)):
    im = Image.new("RGB", (w, h), bg); return im, ImageDraw.Draw(im)


def T(d, xy, s, font, fill=(25, 25, 25)): d.text(xy, s, font=font, fill=fill)


def photo(im, r, angle=0.0, contrast=1.0, bright=1.0, blur=0.0, noise=0, bg=(70, 65, 60), size=None):
    im = ImageEnhance.Contrast(im).enhance(contrast)
    im = ImageEnhance.Brightness(im).enhance(bright)
    im = im.rotate(angle, expand=True, fillcolor=bg, resample=Image.BICUBIC)
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
    if size: im = im.resize(size)
    if noise:
        px = im.load(); w, h = im.size
        for _ in range(noise):
            x, y = r.randrange(w), r.randrange(h); v = r.randint(-35, 35); p = px[x, y]
            px[x, y] = tuple(max(0, min(255, c + v)) for c in p)
    return im


def iso2us(s): y, m, d = s.split("-"); return f"{m}/{d}/{y}"
def iso2eu(s): y, m, d = s.split("-"); return f"{d}.{m}.{y}"


def b01(t, r):
    im, d = page(1600, 1250, (236, 244, 250))
    T(d, (60, 40), "CHILDHOOD IMMUNIZATION RECORD", F(TAHB, 50), (30, 60, 120))
    T(d, (60, 115), f"Child: {t['member'][0]}      Born: {iso2us(t['member'][1])}", F(TAHOMA, 34))
    T(d, (60, 165), "Parent: Katarzyna Ostrowski     Clinic: Little Oaks Pediatrics", F(TAHOMA, 30))
    cols = [60, 430, 760, 1150]
    for i, h in enumerate(["Vaccine", "Dose", "Date given", "Given by"]): T(d, (cols[i], 250), h, F(TAHB, 32))
    hand = ImageFont.truetype(HAND, 38)
    doses = {}
    y = 315
    for name, date in t["vaccines"]:
        doses[name] = doses.get(name, 0) + 1
        d.line((60, y - 12, 1540, y - 12), fill=(150, 170, 190), width=2)
        for i, v in enumerate([name, f"#{doses[name]}", iso2us(date), r.choice(["RN J.P.", "MA T.K.", "RN S.L."])]):
            T(d, (cols[i] + r.randint(-5, 5), y), v, hand, (20, 30, 110))
        y += 105
    photo(im, r, angle=-5, contrast=0.8, blur=0.7, noise=30000, size=(1500, 1250)).save(OUT / "b01_child_vaccines.jpg", quality=62)


def b02(t, r):
    im, d = page(1700, 2100)
    mono = F("Courier New Bold.ttf", 30)
    T(d, (60, 50), "OAKHURST FAMILY PHARMACY - PATIENT MEDICATION PROFILE", F("Courier New Bold.ttf", 34))
    T(d, (60, 110), f"PATIENT: FAIRWEATHER, GERALD   DOB: {iso2us(t['member'][1])}   PRINTED 12/01/2026", mono)
    T(d, (60, 200), "RX#      DRUG / STRENGTH            SIG                    QTY  REFILLS  LAST FILL", mono)
    y = 260
    for i, (n, s, how, _) in enumerate(t["meds"]):
        rx = str(4400100 + 37 * i)
        line = f"{rx}  {(n.upper() + ' ' + s.upper()):<26} {how.upper():<22} {r.choice([30, 90]):>3}  {[3, 5, 0, 2, 1][i]:>4}     {['11/02', '10/28', '11/15', '11/20', '09/30'][i]}/26"
        T(d, (60, y), line, mono); y += 64
        T(d, (60, y), f"         NDC 0093-{1000 + i * 13:04d}-56   PRICE $ {4 + i * 3}.{i}0   COPAY $ 0.00", F("Courier New.ttf", 26), (90, 90, 90)); y += 70
    T(d, (60, y + 40), "TOTAL ACTIVE PRESCRIPTIONS: 5      PHARMACIST: L. MBATHA, RPH", mono)
    im.save(OUT / "b02_pharmacy_printout.png")


def b03(t, r):
    im, d = page(1700, 2000, (252, 252, 248))
    T(d, (80, 60), "Galway Clinical Biochemistry", F(GEORGIA, 50))
    T(d, (80, 135), f"Name: KEARNEY, Siobhan   D.O.B. {iso2eu(t['member'][1])}   Specimen received 03.11.2026", F(GEORGIA, 30))
    y = 240
    for hd, x in (("Analyte", 80), ("Result", 640), ("Units", 860), ("Reference interval", 1140)): T(d, (x, y), hd, F(GEORGIA, 34))
    y += 70
    for n, v, u, ref in t["labs"]:
        flag = {"Haemoglobin": "", "eGFR": " L"}.get(n, " H")
        for txt, x in ((n, 80), (v + flag, 640), (u.replace("umol", "µmol"), 860), (ref, 1140)): T(d, (x, y), txt, F(GEORGIA, 32))
        y += 66
    T(d, (80, y + 40), "Comment: HbA1c consistent with diabetes range; repeat to confirm.", F(GEORGIA, 28))
    photo(im, r, angle=2.5, contrast=0.75, blur=0.9, noise=35000, size=(1500, 1765)).save(OUT / "b03_si_units_lab.jpg", quality=60)


def b04(t, r):
    im, d = page(1700, 1800)
    T(d, (80, 60), "Children's Lakeside Hospital Laboratory", F(VERDB, 44))
    T(d, (80, 135), f"Patient: BRANDT, LEO   DOB {iso2us(t['member'][1])}   Sex: M", F(VERD, 30))
    T(d, (80, 180), "Parent/guardian: Hanna Brandt (mother)   Ordering: Dr. Felix Amara", F(VERD, 30))
    T(d, (80, 225), "Copy to: Hanna Brandt, 14 Pier Road", F(VERD, 30))
    y = 320
    for hd, x in (("Test", 80), ("Value", 620), ("Unit", 820), ("Expected", 1040)): T(d, (x, y), hd, F(VERDB, 32))
    y += 60
    for n, v, u, ref in t["labs"]:
        for txt, x in ((n, 80), (v, 620), (u.replace("ug", "µg"), 820), (ref, 1040)): T(d, (x, y), txt, F(VERD, 32))
        y += 60
    T(d, (80, y + 40), "Mother's sample (Hanna Brandt) for lead screening received separately; result to follow.", F(VERD, 26))
    g = im.convert("L").filter(ImageFilter.GaussianBlur(0.6)).point(lambda v: 255 if v > 175 else int(v * 0.5))
    g.save(OUT / "b04_two_names.pdf", resolution=200)


def b05(t, r):
    im, d = page(1600, 1300)
    T(d, (60, 40), "URINALYSIS - Sunbridge Urgent Care", F(TAHB, 46))
    T(d, (60, 110), f"Imani Okeke  |  DOB {iso2us(t['member'][1])}  |  Collected 11/27/2026 09:40", F(TAHOMA, 30))
    y = 200
    for hd, x in (("Parameter", 60), ("Result", 620), ("Reference", 980)): T(d, (x, y), hd, F(TAHB, 32))
    y += 62
    for n, v, u, ref in t["labs"]:
        for txt, x in ((n, 60), (v, 620), (ref, 980)): T(d, (x, y), txt, F(TAHOMA, 32))
        y += 60
    T(d, (60, y + 30), "Culture sent.", F(TAHOMA, 28))
    photo(im, r, angle=90, contrast=0.85, blur=0.8, noise=25000, size=(1300, 1600)).save(OUT / "b05_rotated_urinalysis.jpg", quality=62)


def b06(t, r):
    im, d = page(1600, 1400)
    T(d, (70, 60), "Ridgeway Endocrine Lab", F(VERDB, 46))
    T(d, (70, 130), f"Domingues, Rafael   {iso2us(t['member'][1])}   Drawn 10/09/2026", F(VERD, 30))
    y = 220
    for n, v, u, ref in t["labs"]:
        T(d, (70, y), n, F(VERD, 34)); T(d, (620, y), v, F(VERDB, 34)); T(d, (820, y), u, F(VERD, 34)); T(d, (1100, y), ref, F(VERD, 34))
        y += 70
    T(d, (70, y + 30), "Pattern suggests primary hypothyroidism. Clinical correlation advised.", F(VERD, 26))
    photo(im, r, angle=-3, contrast=0.55, bright=0.28, blur=1.0, noise=40000, bg=(15, 12, 10), size=(1500, 1320)).save(OUT / "b06_dark_thyroid.jpg", quality=58)


def b07(t, r):
    im, d = page(1700, 2000)
    T(d, (70, 50), "Hospital San Rafael - Alta / Discharge", F(GEORGIA, 46))
    T(d, (70, 125), "Paciente / Patient: Valentina Rojas    Fecha / Date: 18/11/2026", F(GEORGIA, 30))
    lines = [("Diagnóstico / Diagnosis:", True), ("Otitis media aguda / Acute otitis media (oído derecho / right ear)", False), ("", False),
             ("Medicamentos / Medicines:", True),
             ("1. Amoxicilina / Amoxicillin 875 mg - cada 12 horas / every 12 hours, 10 días / days", False),
             ("2. Ibuprofeno / Ibuprofen 400 mg - cada 8 horas si hay dolor / every 8 hours as needed for pain", False), ("", False),
             ("Regrese si / Return if:", True), ("fiebre más de 3 días / fever more than 3 days; dolor fuerte / severe pain", False)]
    y = 210
    for s, bold in lines:
        T(d, (70, y), s, F("Georgia Bold.ttf" if bold else GEORGIA, 32)); y += 60
    photo(im, r, angle=1.5, contrast=0.8, blur=0.8, noise=30000, size=(1500, 1765)).save(OUT / "b07_bilingual_discharge.jpg", quality=62)


def b08(t, r):
    im, d = page(1800, 1700)
    T(d, (70, 50), "Northgate Pediatric & Adult Laboratory", F(TAHB, 46))
    T(d, (70, 120), f"Patient: Noor Haddad   Sex: F   DOB {iso2us(t['member'][1])} (12 y)   Collected 11/03/2026", F(TAHOMA, 30))
    y = 210
    for hd, x in (("Test", 70), ("Result", 560), ("Units", 760), ("Reference ranges", 980)): T(d, (x, y), hd, F(TAHB, 32))
    refs = {"Hemoglobin": ["Male: 13.5-17.5", "Female: 12.0-15.5", "Child 6-12 y: 11.5-15.5"],
            "Ferritin": ["Male: 24-336", "Female: 11-307"],
            "Alkaline phosphatase": ["Child 2-15 y: 100-390", "Adult: 44-147"],
            "Creatinine": ["Male: 0.74-1.35", "Female: 0.59-1.04", "Child: 0.3-0.7"]}
    y += 64
    for n, v, u, _ in t["labs"]:
        T(d, (70, y), n, F(TAHOMA, 32)); T(d, (560, y), v, F(TAHOMA, 32)); T(d, (760, y), u, F(TAHOMA, 32))
        for k, rr in enumerate(refs[n]): T(d, (980, y + k * 44), rr, F(TAHOMA, 28))
        y += 44 * len(refs[n]) + 30
    im.save(OUT / "b08_age_sex_ranges.png")


def b09(t, r):
    im, d = page(1600, 1400)
    T(d, (70, 60), "Cedar Valley Hospital - Basic Metabolic Panel", F(VERDB, 42))
    T(d, (70, 130), f"PRICE, WALTER  DOB {iso2us(t['member'][1])}  Collected 11/29/2026 06:10", F(VERD, 30))
    y = 220
    for hd, x in (("Test", 70), ("Result", 520), ("Units", 760), ("Range", 1020)): T(d, (x, y), hd, F(VERDB, 32))
    y += 62
    ky = None
    for n, v, u, ref in t["labs"]:
        if n == "Potassium": ky = y
        flag = " H" if n == "Potassium" else ""
        for txt, x in ((n, 70), (v + flag, 520), (u, 760), (ref, 1020)): T(d, (x, y), txt, F(VERD, 32))
        y += 62
    pen = (25, 60, 170)
    d.line((500, ky + 20, 640, ky + 20), fill=pen, width=5)  # struck through
    d.ellipse((480, ky - 15, 660, ky + 55), outline=pen, width=4)
    T(d, (1260, ky - 70), "hemolyzed!", ImageFont.truetype(MARK, 44), pen)
    T(d, (1260, ky - 20), "repeat 4.4", ImageFont.truetype(MARK, 48), pen)
    d.line((660, ky + 10, 1250, ky - 10), fill=pen, width=4)
    photo(im, r, angle=1.8, contrast=0.85, blur=0.7, noise=25000, size=(1500, 1310)).save(OUT / "b09_handwritten_over_value.jpg", quality=64)


def b10(t, r):
    im, d = page(1500, 1400, (250, 250, 245))
    T(d, (60, 50), "Dr. Ines Kowalczyk, MD  -  Willow Creek Allergy & Asthma", F(GEORGIA, 36))
    T(d, (60, 105), "Rx      Date: 11/30/2026", F(GEORGIA, 34))
    T(d, (60, 160), f"Patient: Esther Lindgren    DOB {iso2us(t['member'][1])}", F(GEORGIA, 32))
    hand = ImageFont.truetype(HAND, 44)
    lines = ["Prednisone 10 mg tablets  #30", "Take 4 tabs once daily x 3 days,", "then 3 tabs daily x 3 days,",
             "then 2 tabs daily x 3 days,", "then 1 tab daily x 3 days, then stop.", "Take with food in the morning.", "Refills: none"]
    y = 260
    for s in lines: T(d, (90 + r.randint(-6, 6), y), s, hand, (20, 20, 90)); y += 95
    T(d, (900, 1200), "I. Kowalczyk", ImageFont.truetype(HAND, 48), (20, 20, 90))
    photo(im, r, angle=-2, contrast=0.85, blur=0.6, noise=25000, size=(1400, 1306)).save(OUT / "b10_prednisone_taper.jpg", quality=64)


def b11(t, r):
    im, d = page(1700, 1200, (250, 246, 232))
    T(d, (60, 40), "Adult Vaccination Card  /  Carte de vaccination", F(TAHB, 42))
    T(d, (60, 105), f"Name: Desmond Achterberg     DOB: {iso2us(t['member'][1])}", F(TAHOMA, 32))
    cols = [60, 520, 830, 1150]
    for i, h in enumerate(["Vaccine", "Date", "Lot no.", "Clinic"]): T(d, (cols[i], 190), h, F(TAHB, 30))
    lots = ["U7421AA", "FL3392", "HB118C", "HB204D", "HB377A", "PCV20-5521"]
    y = 250
    hand = ImageFont.truetype(HAND, 36)
    for (n, date), lot in zip(t["vaccines"], lots):
        d.line((60, y - 10, 1640, y - 10), fill=(140, 140, 140), width=2)
        for i, v in enumerate([n, iso2us(date), lot, "Elmwood Health"]): T(d, (cols[i] + r.randint(-4, 4), y), v, hand, (25, 25, 95))
        y += 120
    stamp = Image.new("RGBA", (420, 420), (0, 0, 0, 0)); sd = ImageDraw.Draw(stamp)
    sd.ellipse((10, 10, 410, 410), outline=(170, 30, 60, 170), width=10)
    sd.text((70, 150), "ELMWOOD", font=F(TAHB, 56), fill=(170, 30, 60, 170))
    sd.text((60, 220), "HEALTH CTR", font=F(TAHB, 48), fill=(170, 30, 60, 170))
    stamp = stamp.rotate(18)
    im.paste(stamp, (900, 380), stamp)
    photo(im, r, angle=3, contrast=0.8, blur=0.8, noise=35000, size=(1600, 1130)).save(OUT / "b11_adult_imm_card.jpg", quality=60)


def b12(t, r):
    im, d = page(1800, 1600)
    T(d, (60, 50), "Medication Reconciliation at Discharge - Mercy Point Hospital", F(VERDB, 38))
    T(d, (60, 115), f"Patient: Margarethe Szabo   DOB {iso2us(t['member'][1])}   Discharge 11/26/2026", F(VERD, 28))
    cols = [60, 560, 860, 1240]
    for i, h in enumerate(["Medicine", "Dose", "How often", "Status at discharge"]): T(d, (cols[i], 200), h, F(VERDB, 30))
    rows = [("Metoprolol succinate", "50 mg", "once daily", "CONTINUE"), ("Atorvastatin", "40 mg", "at night", "CONTINUE"),
            ("Lisinopril", "10 mg (was 20 mg)", "once daily", "CHANGED - dose lowered"), ("Apixaban", "5 mg", "twice daily", "NEW"),
            ("Furosemide", "20 mg", "once daily", "NEW"), ("Glipizide", "5 mg", "once daily", "STOP - low sugars"),
            ("Naproxen", "500 mg", "twice daily", "STOP - do not take with apixaban")]
    y = 265
    for row in rows:
        d.line((60, y - 12, 1740, y - 12), fill=(170, 170, 170), width=2)
        for i, v in enumerate(row): T(d, (cols[i], y), v, F(VERD, 28))
        y += 80
    g = im.convert("L").rotate(-0.9, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
    g.save(OUT / "b12_med_reconciliation.pdf", resolution=200)


for fn in (b01, b02, b03, b04, b05, b06, b07, b08, b09, b10, b11, b12):
    name = next(k for k in DOCS if k.startswith(fn.__name__ + "_"))
    fn(DOCS[name], rng(name))
json.dump(DOCS, open(OUT / "truth.json", "w"), indent=1)
print(sorted(p.name for p in OUT.iterdir()))
