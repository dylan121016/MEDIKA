"""Render the nine synthetic hard documents from truth.py with Pillow only.
usage: python make_docs.py OUTDIR"""
import json, math, random, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageEnhance, ImageOps

sys.path.insert(0, str(Path(__file__).parent))
from truth import DOCS

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
random.seed(7)
SUP = "/System/Library/Fonts/Supplemental/"
F = lambda name, size: ImageFont.truetype(SUP + name, size)
ARIAL, ARIALB, COUR, TIMES = "Arial.ttf", "Arial Bold.ttf", "Courier New.ttf", "Times New Roman.ttf"
HAND = "/System/Library/Fonts/Noteworthy.ttc"


def page(w=1700, h=2200, bg=(255, 255, 255)):
    im = Image.new("RGB", (w, h), bg)
    return im, ImageDraw.Draw(im)


def text(d, xy, s, font, fill=(20, 20, 20)):
    d.text(xy, s, font=font, fill=fill)


def phone(im, angle=0, contrast=1.0, blur=0.0, noise=0, bg=(90, 80, 70), out=(1500, 2000)):
    im = ImageEnhance.Contrast(im).enhance(contrast)
    im = im.rotate(angle, expand=True, fillcolor=bg, resample=Image.BICUBIC)
    if blur:
        im = im.filter(ImageFilter.GaussianBlur(blur))
    im = im.resize(out)
    if noise:
        px = im.load()
        for _ in range(noise):
            x, y = random.randrange(out[0]), random.randrange(out[1])
            v = random.randint(-40, 40)
            r, g, b = px[x, y]
            px[x, y] = (max(0, min(255, r + v)),) * 3 if False else (max(0, min(255, r + v)), max(0, min(255, g + v)), max(0, min(255, b + v)))
    return im


def shade(im, strength=0.35):
    """Uneven light: darker to one corner."""
    w, h = im.size
    grad = Image.linear_gradient("L").resize((w, h)).rotate(35, expand=False)
    dark = Image.new("RGB", (w, h), (0, 0, 0))
    return Image.composite(dark, im, grad.point(lambda v: int(v * strength)))


def lab_table(d, x, y, rows, font, cols=(0, 520, 760, 1000), header=("Test", "Result", "Units", "Reference")):
    for i, hd in enumerate(header):
        text(d, (x + cols[i], y), hd, F(ARIALB, font.size))
    y += font.size + 22
    for r in rows:
        for i, v in enumerate(r):
            text(d, (x + cols[i], y), v, font)
        y += font.size + 20
    return y


def header(d, lab, patient, dob, date, y=80):
    text(d, (100, y), lab, F(ARIALB, 52))
    text(d, (100, y + 80), f"Patient: {patient}    DOB: {dob}    Collected: {date}", F(ARIAL, 30))
    d.line((100, y + 130, 1600, y + 130), fill=(60, 60, 60), width=3)
    return y + 170


def us(date):  # 2026-10-14 -> 10/14/2026
    y, m, dd = date.split("-")
    return f"{m}/{dd}/{y}"


def doc01(t):
    im, d = page()
    y = header(d, "Riverbend Community Clinic Laboratory", "Hollis, Marta", "03/09/1971", us(t["date"]))
    y = lab_table(d, 100, y + 20, [(n, v, u, r) for n, v, u, r in t["labs"]], F(ARIAL, 34))
    text(d, (100, y + 40), "Results reviewed by clinic staff. Call with questions.", F(ARIAL, 28))
    im = shade(phone(im, angle=7, contrast=0.45, blur=1.1, noise=60000, out=(1400, 1850)), 0.45)
    im.save(OUT / "01_phone_lab_skewed.jpg", quality=62)


def doc02(t):
    im, d = page(1600, 1900, (250, 248, 238))
    for yy in range(200, 1900, 90):
        d.line((60, yy, 1540, yy), fill=(170, 190, 220), width=2)
    d.line((180, 0, 180, 1900), fill=(230, 160, 160), width=2)
    hand = ImageFont.truetype(HAND, 58)
    text(d, (220, 110), "My medicines - updated Nov 2026", hand, (30, 40, 110))
    y = 215
    for n, dose, how in t["meds"]:
        text(d, (220 + random.randint(-10, 10), y), f"{n}  {dose}  {how}", hand, (25, 35, 120))
        y += 180
    text(d, (220, y), "(ask Dr Pell about the statin)", ImageFont.truetype(HAND, 44), (25, 35, 120))
    im = phone(im, angle=-3, contrast=0.85, blur=0.6, noise=20000, bg=(200, 190, 170), out=(1500, 1800))
    im.save(OUT / "02_handwritten_med_list.jpg", quality=70)


def doc03(t):
    im, d = page(1800, 900, (255, 255, 255))
    text(d, (60, 40), "WESTGATE PHARMACY   (555) 010-4477", F(ARIALB, 40))
    text(d, (60, 110), "Rx# 6638217     Filled: 11/02/2026", F(ARIAL, 34))
    text(d, (60, 170), "DANIELA FROST", F(ARIALB, 46))
    text(d, (60, 260), "AMOXICILLIN 500 MG CAPSULE", F(ARIALB, 56))
    text(d, (60, 350), "TAKE 1 CAPSULE BY MOUTH THREE TIMES", F(ARIAL, 44))
    text(d, (60, 410), "DAILY FOR 10 DAYS UNTIL ALL TAKEN", F(ARIAL, 44))
    text(d, (60, 500), "QTY: 30     REFILLS: 0     DR. A. NWOSU", F(ARIAL, 36))
    text(d, (60, 580), "Generic for AMOXIL", F(ARIAL, 32))
    # curve: shift columns vertically along a sine (label wrapped on a bottle)
    w, h = im.size
    out = Image.new("RGB", (w, h + 120), (235, 150, 40))
    for x in range(w):
        dy = int(60 * math.sin(math.pi * x / w))
        out.paste(im.crop((x, 0, x + 1, h)), (x, 60 - dy + 30))
    # squash the edges like a cylinder seen from the front
    cols = []
    for i in range(1400):
        t_ = (i / 1400) * 2 - 1
        src = int((math.asin(t_ * 0.95) / math.asin(0.95) + 1) / 2 * (w - 1))
        cols.append(out.crop((src, 0, src + 1, out.height)))
    cyl = Image.new("RGB", (1400, out.height))
    for i, c in enumerate(cols):
        cyl.paste(c, (i, 0))
    cyl = shade(cyl, 0.3).filter(ImageFilter.GaussianBlur(0.9))
    cyl = cyl.rotate(-4, expand=True, fillcolor=(235, 150, 40))
    cyl.save(OUT / "03_bottle_label.jpg", quality=65)


def doc04(t):
    im, d = page(1800, 1150, (245, 240, 225))
    text(d, (60, 40), "COVID-19 and Adult Immunization Record Card", F(ARIALB, 44))
    text(d, (60, 110), "Name: Theo Vandermeer      Date of birth: 06/30/1958", F(ARIAL, 34))
    cols = [60, 600, 980, 1350]
    for i, hd in enumerate(["Vaccine", "Product / Manufacturer", "Date", "Clinic site"]):
        text(d, (cols[i], 200), hd, F(ARIALB, 32))
    rows = [("Influenza", "Fluzone HD", "10/03/2026", "CVS #2291"),
            ("COVID-19", "Moderna Spikevax", "09/15/2026", "CVS #2291"),
            ("Tdap", "Boostrix", "04/22/2021", "Elm St Clinic"),
            ("Shingrix 1", "GSK", "02/10/2025", "Elm St Clinic"),
            ("Shingrix 2", "GSK", "05/12/2025", "Elm St Clinic")]
    hand = ImageFont.truetype(HAND, 40)
    y = 270
    for r in rows:
        d.line((60, y - 10, 1740, y - 10), fill=(120, 120, 120), width=2)
        for i, v in enumerate(r):
            text(d, (cols[i] + random.randint(-6, 6), y), v, hand, (20, 30, 90))
        y += 120
    im = phone(im, angle=4, contrast=0.7, blur=0.8, noise=40000, bg=(60, 70, 60), out=(1700, 1150))
    im.save(OUT / "04_vaccine_card.jpg", quality=60)


def doc05(t):
    im, d = page(1700, 2200)
    text(d, (100, 70), "St. Albans Regional Hospital - Discharge Summary", F(ARIALB, 44))
    text(d, (100, 140), "Patient: Rosalind Achebe   MRN 55102397   Discharged: 11/20/2026", F(ARIAL, 30))
    d.line((100, 190, 1600, 190), fill=(0, 0, 0), width=3)
    d.line((850, 210, 850, 2050), fill=(0, 0, 0), width=2)
    f = F(TIMES, 30); fb = F(ARIALB, 32)
    left = ["DIAGNOSES", "1. Community-acquired pneumonia,", "   right lower lobe", "2. Type 2 diabetes", "3. Hypertension", "",
            "HOSPITAL COURSE", "Admitted with fever and cough.", "Chest X-ray showed right lower", "lobe consolidation. Treated",
            "with IV ceftriaxone, then oral", "antibiotics. Afebrile for 48", "hours before discharge.", "",
            "LABS AT DISCHARGE", "WBC 9.1 x10^3/uL", "Creatinine 0.9 mg/dL"]
    right = ["DISCHARGE MEDICATIONS", "Amoxicillin-clavulanate 875 mg", "  twice daily for 5 days", "Metformin 1000 mg twice daily",
             "Amlodipine 5 mg daily", "", "FOLLOW-UP", "Primary care in 1 week.", "Repeat chest X-ray in 6 weeks.", "",
             "Return if fever, chest pain,", "or shortness of breath."]
    for col, lines, x in ((0, left, 110), (1, right, 880)):
        y = 230
        for ln in lines:
            text(d, (x, y), ln, fb if ln.isupper() else f)
            y += 52
    im = im.convert("L").rotate(1.2, expand=False, fillcolor=255).filter(ImageFilter.GaussianBlur(0.7))
    im = im.point(lambda v: 255 if v > 170 else int(v * 0.6))
    im.save(OUT / "05_two_column_discharge.pdf", resolution=200)


def doc06(t):
    im, d = page(1700, 2200)
    text(d, (60, 20), "11/30/2026 14:22   FROM: 555 019 8820 NORTHLAKE LAB   TO: DR KESSLER   P.1/1", F(COUR, 26))
    y = header(d, "NORTHLAKE REFERENCE LABORATORY", "Okonjo, Bernard", "11/14/1966", us(t["date"]), y=100)
    y = lab_table(d, 100, y + 20, [(n, v, u, r) for n, v, u, r in t["labs"]], F("Courier New Bold.ttf", 36),
                  cols=(0, 560, 780, 1020), header=("TEST", "RESULT", "UNITS", "REF RANGE"))
    text(d, (100, y + 40), "Fasting specimen. ** Final report **", F(COUR, 30))
    im = im.convert("L").resize((1020, 1320)).resize((1700, 2200))  # fax resolution (~120 dpi)
    px = im.load()
    for _ in range(45000):
        x, yy = random.randrange(1700), random.randrange(2200)
        px[x, yy] = 0 if random.random() < 0.5 else 255
    for yy in range(0, 2200, 173):  # scan streaks
        for x in range(1700):
            if random.random() < 0.3:
                px[x, yy] = 0
    im = im.point(lambda v: 255 if v > 165 else 0).rotate(-0.8, fillcolor=255)
    im.save(OUT / "06_fax_lab.pdf", resolution=200)


def doc07(t):
    im, d = page(1700, 2000, (248, 250, 252))
    text(d, (80, 60), "Lumen Health  |  Your lab results", F(ARIALB, 50))
    text(d, (80, 140), "For: Ana Ruiz-Pellegrini     Sample taken 5 Aug 2026", F(ARIAL, 32))
    x0, y0 = 80, 240
    for i, (n, v, u, r) in enumerate(t["labs"]):
        x = x0 + (i % 2) * 800; y = y0 + (i // 2) * 520
        d.rounded_rectangle((x, y, x + 740, y + 460), 30, outline=(180, 190, 210), width=4, fill=(255, 255, 255))
        text(d, (x + 40, y + 40), n.upper(), F(ARIALB, 34), (60, 70, 100))
        text(d, (x + 40, y + 120), v, F(ARIALB, 110), (30, 30, 30))
        text(d, (x + 40 + 70 * len(v), y + 170), u, F(ARIAL, 40), (90, 90, 90))
        lo, hi = r.split("-")
        text(d, (x + 40, y + 300), f"Typical range {lo} to {hi} {u}", F(ARIAL, 30), (90, 90, 90))
        d.rectangle((x + 40, y + 370, x + 700, y + 390), fill=(220, 225, 235))
    im.save(OUT / "07_card_layout_lab.png")


def doc08(t):
    im, d = page(1700, 1500)
    y = header(d, "Mesa Verde Medical Group - Chemistry", "Lindqvist, Petra", "12/02/1980", us(t["date"]))
    rows = [(n, v, u, r) for n, v, u, r in t["labs"][:3]] + [t["obscured"][0]] + [t["labs"][3]]
    y = lab_table(d, 100, y + 20, rows, F(ARIAL, 36), cols=(0, 520, 760, 1060))
    im = phone(im, angle=-2, contrast=0.9, blur=0.8, noise=30000, out=(1700, 1500))
    # glare: a bright blob over the AST row; then cut off the right edge (reference column)
    glare = Image.new("L", im.size, 0)
    gd = ImageDraw.Draw(glare)
    ast_y = 250 + 20 + 58 + 3 * 56 + 18  # centre of the AST row (4th result row)
    gd.ellipse((560, ast_y - 45, 1080, ast_y + 50), fill=255)
    glare = glare.filter(ImageFilter.GaussianBlur(18))
    white = Image.new("RGB", im.size, (255, 255, 250))
    im = Image.composite(white, im, glare)
    im = im.crop((0, 0, 1270, 1500))
    im.save(OUT / "08_glare_cutoff.jpg", quality=65)


def doc09(t):
    im, d = page(1700, 2200)
    text(d, (100, 80), "Harbor Kidney & Diabetes Associates", F(ARIALB, 46))
    text(d, (100, 150), "November 25, 2026", F(TIMES, 32))
    para = [
        "Dear Dr. Okafor-Lind,",
        "",
        "Thank you for referring Mr. Gideon Mbeki, whom I saw today. He has type 2 diabetes,",
        "diagnosed eleven years ago, and chronic kidney disease stage 3a. His most recent",
        "hemoglobin A1c was 7.9% and his eGFR was 52 mL/min/1.73m2, both from his visit this",
        "month. Urine albumin was not repeated.",
        "",
        "I have started empagliflozin 10 mg once daily, which should help both his glucose",
        "and his kidneys. Please continue metformin 1000 mg twice daily. We discussed sick-day",
        "rules and when to pause these medicines.",
        "",
        "I will see him again in three months with repeat kidney function tests.",
        "",
        "Kind regards,",
        "Dr. Yusuf Haddad, Nephrology",
    ]
    y = 260
    for ln in para:
        text(d, (100, y), ln, F(TIMES, 34)); y += 56
    im = shade(phone(im, angle=3, contrast=0.6, blur=0.9, noise=40000, out=(1500, 1950)), 0.4)
    im.save(OUT / "09_letter_prose.jpg", quality=60)


for fn in (doc01, doc02, doc03, doc04, doc05, doc06, doc07, doc08, doc09):
    key = fn.__name__.replace("doc", "")
    name = next(k for k in DOCS if k.startswith(key))
    fn(DOCS[name])
json.dump(DOCS, open(OUT / "truth.json", "w"), indent=1)
print(sorted(p.name for p in OUT.iterdir()))
