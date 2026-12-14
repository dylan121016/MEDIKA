"""Render the second blind set from truth3.py (Pillow only). usage: python make_docs3.py OUTDIR"""
import json, random, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).parent))
from truth3 import DOCS

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
SUP = "/System/Library/Fonts/Supplemental/"
def F(name, size): return ImageFont.truetype(SUP + name, size)
HAND = "/System/Library/Fonts/Noteworthy.ttc"
CHALK = SUP + "Chalkboard.ttc"
TREB, TREBB, PAL, PALB = "Trebuchet MS.ttf", "Trebuchet MS Bold.ttf", "Arial Narrow.ttf", "Arial Narrow Bold.ttf"


def page(w=1700, h=2200, bg=(255, 255, 255)):
    im = Image.new("RGB", (w, h), bg); return im, ImageDraw.Draw(im)


def T(d, xy, s, font, fill=(25, 25, 25)): d.text(xy, s, font=font, fill=fill)


def photo(im, r, angle=0.0, contrast=1.0, bright=1.0, blur=0.0, noise=0, bg=(70, 65, 60), size=None):
    im = ImageEnhance.Contrast(im).enhance(contrast); im = ImageEnhance.Brightness(im).enhance(bright)
    im = im.rotate(angle, expand=True, fillcolor=bg, resample=Image.BICUBIC)
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
    if size: im = im.resize(size)
    if noise:
        px = im.load(); w, h = im.size
        for _ in range(noise):
            x, y = r.randrange(w), r.randrange(h); v = r.randint(-35, 35)
            px[x, y] = tuple(max(0, min(255, c + v)) for c in px[x, y])
    return im


def us(s): y, m, d = s.split("-"); return f"{m}/{d}/{y}"


def c01(t, r):
    im, d = page(1800, 1300)
    T(d, (60, 50), "Brookhaven Medical Center - Cumulative Results", F(TREBB, 46))
    T(d, (60, 120), f"OSEI, HARRIET   DOB {us(t['member'][1])}   Renal panel, last 3 results", F(TREB, 30))
    dates = ["2026-06-10", "2026-09-02", "2026-11-30"]
    cols = [60, 560, 860, 1160, 1460]
    for i, h in enumerate(["Test (units)", us(dates[0]), us(dates[1]), us(dates[2]), "Range"]): T(d, (cols[i], 220), h, F(TREBB, 32))
    y = 290
    for name, unit, rng_ in (("Creatinine", "mg/dL", "0.6-1.1"), ("Potassium", "mmol/L", "3.5-5.1")):
        vals = [v for n, v, u, dt in t["labs"] if n == name]
        T(d, (cols[0], y), f"{name} ({unit})", F(TREB, 32))
        for i, v in enumerate(vals):
            flag = "H" if (name == "Creatinine" and float(v) > 1.1) or (name == "Potassium" and float(v) > 5.1) else ""  # glued
            T(d, (cols[i + 1], y), v + flag, F(TREB, 32))
        T(d, (cols[4], y), rng_, F(TREB, 32)); y += 80
    T(d, (60, y + 40), "eGFR not reported on this summary. Most recent result on the right.", F(TREB, 28))
    im.save(OUT / "c01_cumulative_labs.png")


def c02(t, r):
    im, d = page(1600, 1000, (250, 252, 255))
    d.rectangle((0, 0, 1600, 160), fill=(120, 40, 140))
    T(d, (50, 40), "Lantoval  (insulin glargine) injection", F(TREBB, 56), (255, 255, 255))
    T(d, (50, 200), "100 units/mL   5 x 3 mL prefilled pens   For subcutaneous use only", F(TREB, 36))
    T(d, (50, 280), "Rx only   Store unopened pens in refrigerator", F(TREB, 32))
    d.rectangle((50, 380, 1150, 720), fill=(255, 255, 255), outline=(60, 60, 60), width=3)  # pharmacy sticker
    T(d, (80, 400), "Northside Pharmacy  Rx 8802291", F("Courier New Bold.ttf", 30))
    T(d, (80, 450), "TOMASZ WIECZOREK", F("Courier New Bold.ttf", 34))
    T(d, (80, 510), "INJECT 22 UNITS UNDER THE SKIN", F("Courier New Bold.ttf", 32))
    T(d, (80, 560), "AT BEDTIME", F("Courier New Bold.ttf", 32))
    T(d, (80, 620), "Filled 11/18/2026   Refills: 2", F("Courier New Bold.ttf", 30))
    photo(im, r, angle=84, contrast=0.85, blur=1.0, noise=30000, bg=(150, 140, 120), size=(1250, 1600)).save(OUT / "c02_insulin_box.jpg", quality=62)  # sideways


def c03(t, r):
    im, d = page(1400, 900, (255, 236, 236))
    d.rectangle((0, 0, 1400, 130), fill=(190, 20, 30))
    T(d, (50, 30), "ALLERGY ALERT CARD", F(TREBB, 64), (255, 255, 255))
    T(d, (50, 170), "Name: Beatrix Nnamdi   Born 02/14/1987", F(TREB, 36))
    T(d, (50, 240), "I am allergic to:", F(TREBB, 38))
    hand = ImageFont.truetype(HAND, 46); y = 310
    for s in ["Penicillin - hives, throat swelling", "Sulfa drugs - rash", "Shellfish - anaphylaxis (EpiPen)", "Latex - itching"]:
        T(d, (90, y), s, hand, (20, 20, 110)); y += 95
    T(d, (50, 760), "In an emergency call: Chidi Nnamdi (husband) 555-0123", F(TREB, 30))
    im.save(OUT / "c03_allergy_card.png")  # the clean, easy control


def c04(t, r):
    im, d = page(1800, 1500)
    T(d, (60, 50), "Sunnyside Children's Clinic - Laboratory", F(PALB, 50))
    T(d, (60, 125), f"Jonah Petrakis   M   DOB {us(t['member'][1])} (age 5)   Collected 11/12/2026", F(PAL, 34))
    cols = [60, 520, 700, 880]
    for i, h in enumerate(["Test", "Result", "Units", "Reference range by age"]): T(d, (cols[i], 220), h, F(PALB, 34))
    bands = {"Hemoglobin": ["1-2 y: 10.5-13.5", "2-6 y: 11.5-13.5", "6-12 y: 11.5-15.5"],
             "Alkaline phosphatase": ["1-9 y: 145-420", "10-15 y: 130-560", "Adult: 40-130"],
             "Phosphorus": ["1-5 y: 4.5-6.5", "6-12 y: 3.6-5.8", "Adult: 2.5-4.5"],
             "Weight": ["(see growth chart)"]}
    y = 290
    for n, v, u, _ in t["labs"]:
        T(d, (cols[0], y), n, F(PAL, 34)); T(d, (cols[1], y), v, F(PALB, 34)); T(d, (cols[2], y), u, F(PAL, 34))
        for k, b in enumerate(bands[n]): T(d, (cols[3], y + k * 44), b, F(PAL, 30))
        y += 44 * len(bands[n]) + 36
    photo(im, r, angle=-1.5, contrast=0.85, blur=0.8, noise=25000, size=(1700, 1417)).save(OUT / "c04_paediatric_bands.jpg", quality=62)


def c05(t, r):
    im, d = page(1500, 1300, (255, 253, 240))
    for yy in range(180, 1300, 80): d.line((40, yy, 1460, yy), fill=(180, 200, 225), width=2)
    hand = ImageFont.truetype(HAND, 46)
    T(d, (60, 60), "Dad's blood pressure - morning, left arm", hand, (20, 40, 120))
    y = 190
    for name, v, dt in t["vitals"]:
        m, dd = dt[5:7], dt[8:10]
        T(d, (80 + r.randint(-8, 8), y), f"{int(m)}/{int(dd)}     {v}     pulse {r.randint(64, 78)}", hand, (20, 40, 120)); y += 160
    T(d, (80, y), "(forgot 11/24)", ImageFont.truetype(HAND, 38), (20, 40, 120))
    photo(im, r, angle=4, contrast=0.85, blur=0.6, noise=20000, size=(1400, 1213)).save(OUT / "c05_bp_log.jpg", quality=64)


def c06(t, r):
    im, d = page(1700, 1600)
    T(d, (70, 60), "Clearwater Dermatopathology", F(TREBB, 44))
    T(d, (70, 130), f"Patient: Lucinda Farrow   DOB {us(t['member'][1])}   Received 11/21/2026", F(TREB, 30))
    lines = ["SPECIMEN: Skin, left upper back, shave biopsy.", "",
             "CLINICAL HISTORY: Changing pigmented lesion; rule out melanoma.", "",
             "FINAL DIAGNOSIS:", "Seborrheic keratosis, irritated type.",
             "No atypia or dysplasia identified. Negative for malignancy.", "",
             "COMMENT: Lesion is completely excised in the planes of section."]
    y = 240
    for s in lines: T(d, (70, y), s, F("Times New Roman Bold.ttf" if s.endswith(":") else "Times New Roman.ttf", 34)); y += 58
    # two pages: the diagnosis is on page 2
    p1, d1 = page(1700, 2200)
    T(d1, (70, 60), "Clearwater Dermatopathology", F(TREBB, 44))
    T(d1, (70, 130), f"Patient: Lucinda Farrow   DOB {us(t['member'][1])}   Received 11/21/2026   Page 1 of 2", F(TREB, 30))
    y = 240
    for s_ in ["SPECIMEN: Skin, left upper back, shave biopsy.", "", "CLINICAL HISTORY: Changing pigmented lesion;",
               "rule out melanoma.", "", "GROSS: Tan-brown shave, 0.8 x 0.6 cm.", "", "(continued on page 2)"]:
        T(d1, (70, y), s_, F("Times New Roman.ttf", 34)); y += 58
    p2, d2 = page(1700, 2200)
    T(d2, (70, 60), "Clearwater Dermatopathology - Lucinda Farrow - Page 2 of 2", F(TREB, 32))
    y = 160
    for s_ in ["FINAL DIAGNOSIS:", "Seborrheic keratosis, irritated type.",
               "No atypia or dysplasia identified. Negative for malignancy.", "",
               "COMMENT: Lesion is completely excised in the planes of section."]:
        T(d2, (70, y), s_, F("Times New Roman Bold.ttf" if s_.endswith(":") else "Times New Roman.ttf", 34)); y += 58
    g1 = p1.convert("L").rotate(0.7, fillcolor=255).filter(ImageFilter.GaussianBlur(0.5))
    g2 = p2.convert("L").rotate(-0.5, fillcolor=255).filter(ImageFilter.GaussianBlur(0.5))
    g1.save(OUT / "c06_biopsy_report.pdf", resolution=200, save_all=True, append_images=[g2])


def c07(t, r):
    im, d = page(1800, 1400)
    T(d, (60, 50), "PRAIRIE LAB SERVICES", F(PALB, 50))
    T(d, (60, 120), f"IYER, PRADEEP  M  {us(t['member'][1])}   Collected 11/25/2026 07:55   Final", F(PAL, 32))
    blocks = [t["labs"][:3], [x if x[0] != "Platelets" else (x[0], "", x[2], x[3]) for x in t["labs"][3:]]]
    for bi, blk in enumerate(blocks):
        x = 60 + bi * 880; y = 220
        T(d, (x, y), "HEMATOLOGY" if bi == 0 else "CHEMISTRY / OTHER", F(PALB, 34)); y += 60
        for n, v, u, _ in blk:
            T(d, (x, y), n, F(PAL, 32)); T(d, (x + 430, y), v, F(PALB, 32)); T(d, (x + 560, y), u, F(PAL, 30)); y += 58
    T(d, (60, 640), "Platelets reviewed on smear. CRP below limit of detection.", F(PAL, 28))
    # handwritten correction: the printed platelet count is struck through and corrected by hand
    px_, py_ = 60 + 880 + 430, 220 + 60 + 2 * 58
    T(d, (px_, py_), "212", F(PALB, 32))
    d.line((px_ - 8, py_ + 18, px_ + 70, py_ + 18), fill=(30, 50, 160), width=5)
    T(d, (px_ - 30, py_ + 42), "221 - corrected,", ImageFont.truetype(HAND, 34), (30, 50, 160))
    T(d, (px_ - 30, py_ + 86), "transcription error. JS 11/25", ImageFont.truetype(HAND, 30), (30, 50, 160))
    photo(im, r, angle=1.0, contrast=0.9, blur=0.7, noise=20000, size=(1700, 1322)).save(OUT / "c07_cbc_diff.jpg", quality=66)


def c08(t, r):
    im, d = page(1500, 1500, (253, 253, 250))
    T(d, (60, 50), "Dr Mathilde Rousseau - Médecin généraliste", F("Georgia.ttf", 38))
    T(d, (60, 105), "12 rue des Lilas, 69003 Lyon   Tél. 04 72 00 00 00", F("Georgia.ttf", 28))
    T(d, (60, 190), "ORDONNANCE                     Lyon, le 22/11/2026", F("Georgia Bold.ttf", 34))
    T(d, (60, 260), "Mme Camille Durand", F("Georgia.ttf", 32))
    hand = ImageFont.truetype(HAND, 44); y = 350
    for s in ["1) Paracétamol 1 g : 1 comprimé 3 fois par jour", "    pendant 5 jours (ne pas dépasser 3 g/jour)",
              "2) Amoxicilline 1 g : 1 comprimé matin et soir", "    pendant 7 jours", "", "QSP 7 jours"]:
        T(d, (80, y), s, hand, (15, 15, 90)); y += 85
    T(d, (950, 1250), "M. Rousseau", ImageFont.truetype(HAND, 50), (15, 15, 90))
    photo(im, r, angle=177, contrast=0.85, blur=0.7, noise=25000, size=(1400, 1400)).save(OUT / "c08_french_prescription.jpg", quality=62)  # upside down


def c09(t, r):
    im, d = page(1700, 1300)
    T(d, (60, 50), "Highland Family Practice - Lipid Panel", F(TREBB, 44))
    T(d, (60, 120), f"McAllister, Ewan   DOB {us(t['member'][1])}   Fasting   10/30/2026", F(TREB, 30))
    rows = [("Total cholesterol", "221", "mg/dL", "<200"), ("Triglycerides", "190", "mg/dL", "<150"),
            ("HDL cholesterol", "44", "mg/dL", ">40"), ("LDL cholesterol (calc)", "139", "mg/dL", "<100")]
    y = 220
    for hd, x in (("Test", 60), ("Result", 700), ("Units", 950), ("Goal", 1200)): T(d, (x, y), hd, F(TREBB, 32))
    y += 64; hdl_y = None
    for n, v, u, g in rows:
        if n.startswith("HDL"): hdl_y = y
        for s, x in ((n, 60), (v, 700), (u, 950), (g, 1200)): T(d, (x, y), s, F(TREB, 32))
        y += 64
    im = photo(im, r, angle=-2, contrast=0.9, blur=1.6, noise=25000, size=(1700, 1300))
    thumb = Image.new("L", im.size, 0); td = ImageDraw.Draw(thumb)
    td.ellipse((640, hdl_y - 30, 900, hdl_y + 70), fill=255)  # a fingertip over the HDL result only
    td.rectangle((860, hdl_y - 5, 1700, hdl_y + 45), fill=255)  # the finger, from the right edge
    thumb = thumb.filter(ImageFilter.GaussianBlur(10))
    im = Image.composite(Image.new("RGB", im.size, (205, 150, 125)), im, thumb)
    im.save(OUT / "c09_thumb_over_lipids.jpg", quality=62)


def c10(t, r):
    im, d = page(1800, 1900)
    T(d, (60, 50), "Riverside General - Discharge Instructions", F(TREBB, 44))
    T(d, (60, 120), f"Dolores Quintero   DOB {us(t['member'][1])}   Discharged 11/28/2026", F(TREB, 30))
    sections = [("Why you were in hospital", ["Acute kidney injury from dehydration. Kidney function is improving.",
                                               "Chest discomfort on day 2: we cannot entirely exclude early angina,",
                                               "so an outpatient stress test has been arranged."]),
                ("Allergies", ["No known drug allergies"]),
                ("Your medicines at home", ["Amlodipine 5 mg daily - keep taking", "Levothyroxine 75 mcg daily - keep taking",
                                            "Metformin 500 mg twice daily - DO NOT take until your kidney blood test",
                                            "     is checked next week; your doctor will tell you when to restart",
                                            "Ibuprofen 400 mg as needed - please leave this one out from now on;",
                                            "     it strains the kidneys. Acetaminophen is fine for pain."]),
                ("Follow-up", ["Blood test (kidney function) in 1 week at your clinic."])]
    y = 220
    for h, ls in sections:
        T(d, (60, y), h, F(TREBB, 36)); y += 60
        for s in ls: T(d, (80, y), s, F(TREB, 31)); y += 52
        y += 30
    g = im.convert("L").rotate(-0.6, fillcolor=255).filter(ImageFilter.GaussianBlur(0.6))
    g.save(OUT / "c10_home_meds_held.pdf", resolution=200)


def c11(t, r):
    im, d = page(1700, 1900, (255, 255, 255))
    T(d, (60, 50), "New Patient Health Questionnaire - Maple Grove Clinic", F(PALB, 44))
    T(d, (60, 120), f"Name: Rowan Ashby     Date of birth: {us(t['member'][1])}", F(PAL, 34))
    hand = ImageFont.truetype(HAND, 40)
    qa = [("Your medical conditions:", "asthma since childhood"),
          ("Medicines you take:", "albuterol inhaler when needed"),
          ("Mother:", "breast cancer at 52, depression"),
          ("Father:", "type 2 diabetes, heart attack at 60"),
          ("Grandparents:", "grandpa had a stroke"),
          ("Anything else?", "no surgeries")]
    y = 230
    for q, a in qa:
        T(d, (60, y), q, F(PALB, 34)); T(d, (560, y - 6), a, hand, (20, 20, 110)); y += 110
        d.line((560, y - 40, 1640, y - 40), fill=(170, 170, 170), width=2)
    T(d, (60, 230 + 2 * 110 - 50), "FAMILY HISTORY", F(PALB, 30), (120, 120, 120))
    photo(im, r, angle=2, contrast=0.85, blur=0.7, noise=25000, size=(1600, 1790)).save(OUT / "c11_family_history_form.jpg", quality=62)


def c12(t, r):
    im, d = page(720, 1700, (246, 244, 238))
    f = F("Courier New Bold.ttf", 28); y = 40
    lines = ["   GREENLEAF PHARMACY #0412", "  880 MARKET ST  555-0198", "", "11/27/2026  14:52  REG 3", "",
             "PATIENT: BERG, SUNNIVA", "", "RX 552910  ATORVASTATIN", "  20MG TAB       QTY 30", "  COPAY              4.00",
             "", "RX 552911  SERTRALINE", "  50MG TAB       QTY 30", "  COPAY              4.00", "",
             "BAND-AIDS 30CT          5.49", "", "SUBTOTAL            13.49", "TAX                  0.45",
             "TOTAL               13.94", "VISA ****4471", "", "  RETURNS WITHIN 30 DAYS", "  RX ITEMS NOT RETURNABLE"]
    for s_ in lines: T(d, (30, y), s_, f, (60, 60, 60)); y += 52
    im = ImageEnhance.Contrast(im).enhance(0.35)  # faded thermal print
    im = photo(im, r, angle=-4, contrast=1.0, bright=1.08, blur=1.1, noise=20000, bg=(110, 100, 90), size=(760, 1700))
    im.save(OUT / "c12_thermal_receipt.jpg", quality=58)


for fn in (c01, c02, c03, c04, c05, c06, c07, c08, c09, c10, c11, c12):
    name = next(k for k in DOCS if k.startswith(fn.__name__ + "_"))
    fn(DOCS[name], random.Random(name))
json.dump(DOCS, open(OUT / "truth.json", "w"), indent=1)
print(sorted(p.name for p in OUT.iterdir()))
