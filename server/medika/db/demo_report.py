"""The fictional, reproducible two-page report in the Rivera sample family."""
from __future__ import annotations

import io
from datetime import date
from typing import Callable

# Key, label, result, unit, lab's printed interval and flag. Each entry
# corresponds to one reading in demo.seed, with a test that compares them.
PANELS = [
    ("Lipid panel", [
        ("ldl", "LDL Cholesterol", "96", "mg/dL", "0 - 99", ""),
        ("hdl", "HDL Cholesterol", "45", "mg/dL", "> 39", ""),
        ("tg", "Triglycerides", "131", "mg/dL", "0 - 149", ""),
        ("chol", "Cholesterol, Total", "167.2", "mg/dL", "100 - 199", ""),
    ]),
    ("Blood chemistry", [
        ("a1c", "Hemoglobin A1c", "5.7", "%", "4.8 - 5.6", "HIGH"),
        ("glu", "Glucose (fasting)", "99", "mg/dL", "65 - 99", ""),
        ("alt", "ALT (SGPT)", "27", "IU/L", "0 - 44", ""),
        ("creat", "Creatinine", "0.96", "mg/dL", "0.76 - 1.27", ""),
    ]),
]
EVIDENCE = {
    row[0]: {"source_page": number, "evidence": " ".join(filter(bool, row[1:])), "read_from": "report layout"}
    for number, (_, rows) in enumerate(PANELS, 1) for row in rows
}


def report(lab: str, born: date, collected: date, simple: Callable) -> tuple[bytes, str]:
    header = [lab, "Patient: Daniel Rivera", f"Date of birth: {born:%m/%d/%Y}", f"Collected: {collected:%m/%d/%Y}"]
    pages = [
        [*header, name, "Test     Result     Units     Reference range     Flag",
         *["   ".join(row[1:]).rstrip() for row in rows], "Fictional sample report"]
        for name, rows in PANELS
    ]
    text = "\n\f\n".join("\n".join(page) for page in pages)
    buf = io.BytesIO()
    try:
        from reportlab.pdfgen.canvas import Canvas
    except ImportError:
        # The lean installer omits the optional fixture tools.
        from pypdf import PdfReader, PdfWriter

        writer = PdfWriter()
        for lines in pages:
            page = simple([("h1", lines[0]), *(("", s) for s in lines[1:])])
            writer.add_page(PdfReader(io.BytesIO(page)).pages[0])
        writer.write(buf)
        return buf.getvalue(), text

    pdf = Canvas(buf, pagesize=(612, 792), invariant=True)
    pdf.setTitle("Lab results | Fictional sample")
    pdf.setAuthor("MEDIKA sample family")
    ink, accent, gray = "#132F38", "#106760", "#45606C"

    def label(x, y, string, size=11, color=ink, bold=False):
        pdf.setFillColor(color)
        pdf.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        pdf.drawString(x, y, string)

    for number, (name, rows) in enumerate(PANELS, 1):
        pdf.setFillColor(accent)
        pdf.rect(0, 784, 612, 8, stroke=0, fill=1)
        label(48, 730, lab, 20, accent, True)
        label(454, 732, "FINAL REPORT", 10, gray, True)
        pdf.setStrokeColor("#C5D2D3")
        pdf.line(48, 705, 564, 705)
        label(48, 665, header[1], 14, ink, True)
        label(48, 643, header[2], 11, gray)
        label(343, 665, header[3], 12, ink, True)
        label(343, 643, "Ordered by Dr. Amara Okafor", 11, gray)
        label(48, 564, name, 24, ink, True)
        pdf.setFillColor("#E7F1F0")
        pdf.rect(48, 498, 516, 34, stroke=0, fill=1)
        widths = (59, 242, 309, 387, 515)
        for x, heading in zip(widths, ("TEST", "RESULT", "UNITS", "REFERENCE", "FLAG")):
            label(x, 511, heading, 9, accent, True)
        for i, row in enumerate(rows):
            y = 469 - 46 * i
            for column, (x, cell) in enumerate(zip(widths, row[1:])):
                if cell:
                    label(x, y, cell, 12 if column != 4 else 10,
                          "#8B4507" if column == 4 else ink, column in (1, 4))
            pdf.line(48, y - 17, 564, y - 17)
        label(48, 244, "About this report", 11, accent, True)
        label(48, 221, "The reference column shows the intervals used by this laboratory.", 11, gray)
        label(48, 203, "Ask the ordering clinician how the results fit your health and other tests.", 11, gray)
        pdf.line(48, 94, 564, 94)
        label(48, 67, "Fictional sample report", 10, gray, True)
        label(48, 50, "All names, dates and results are invented.", 10, gray)
        label(500, 67, f"Page {number} of {len(PANELS)}", 10, gray)
        pdf.showPage()
    pdf.save()
    return buf.getvalue(), text
