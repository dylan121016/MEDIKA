"""Children's reference ranges (birth to 18), from fetched, cited laboratory pages.

Merged into ``labs.LABS`` at import (see ``labs._with_children``). Each band: (age from, age to,
sex, low, high) in years, the age to exclusive. Fetched 2026-12-08 by the brain builder; sources,
quotes and what was left out are in docs/sources.md, "Children's reference ranges".
"""

from __future__ import annotations

# key: (source key, [bands], note or None)
CHILD_BANDS: dict[str, tuple[str, list[tuple[float, float, str | None, float | None, float | None]], str | None]] = {
    "hemoglobin": ("ohsu-cbc", [(0.0822, 0.5, None, 9.5, 14.0), (0.5, 2, None, 10.5, 13.5), (2, 6, None, 11.5, 13.5), (6, 12, None, 11.5, 15.5), (12, 18, "male", 13.0, 16.0), (12, 18, "female", 12.0, 16.0)], None),
    "hematocrit": ("ohsu-cbc", [(0.0822, 0.5, None, 28.0, 42.0), (0.5, 2, None, 33.0, 39.0), (2, 6, None, 34.0, 40.0), (6, 12, None, 35.0, 45.0), (12, 18, "male", 37.0, 49.0), (12, 18, "female", 36.0, 46.0)], None),
    "mcv": ("ohsu-cbc", [(0, 0.0082, None, 95, 121), (0.0082, 0.0822, None, 85, 126), (0.0822, 0.1667, None, 77, 115), (0.1667, 0.5, None, 74, 108), (0.5, 2, None, 70, 86), (2, 6, None, 75, 87), (6, 12, None, 77, 95), (12, 18, None, 78, 100)], None),
    "wbc": ("ohsu-cbc", [(0, 0.0822, None, 5.5, 19.9), (0.0822, 0.5, None, 7.4, 16.3), (0.5, 2, None, 6.3, 14.8), (2, 6, None, 5.0, 13.2), (6, 12, None, 4.8, 11.8), (12, 18, None, 4.9, 15.5)], None),
    "platelets": ("ohsu-cbc", [(0, 0.0822, None, 250, 450), (0.0822, 2, None, 250, 600), (2, 12, None, 200, 450), (12, 18, None, 150, 400)], None),
    "ferritin": ("labcorp-ferritin", [(0, 0.0274, "male", 20, 273), (0, 0.0274, "female", 20, 129), (0.0274, 0.0849, "male", 20, 273), (0.0274, 0.0849, "female", 20, 111), (0.0849, 0.1671, "male", 20, 273), (0.0849, 0.1671, "female", 20, 154), (0.1671, 0.3315, "male", 20, 273), (0.1671, 0.3315, "female", 20, 211), (0.3315, 0.4137, "male", 20, 95), (0.3315, 0.4137, "female", 20, 102), (0.4137, 1, "male", 20, 95), (0.4137, 1, "female", 20, 110), (1, 6, "male", 20, 64), (1, 6, "female", 20, 71), (6, 12, "male", 20, 77), (6, 12, "female", 20, 79), (12, 18, "male", 30, 124), (12, 18, "female", 30, 77)], "Lower limits are the lab's iron-deficiency thresholds (20 ng/mL in young children, 30 from 12)."),
    "creatinine": ("ohsu-creatinine", [(0, 0.1667, None, 0.31, 0.92), (0.1667, 1, None, 0.16, 0.39), (1, 3, None, 0.17, 0.35), (3, 5, None, 0.26, 0.42), (5, 7, None, 0.29, 0.48), (7, 9, None, 0.34, 0.55), (9, 11, None, 0.32, 0.64), (11, 13, None, 0.42, 0.71), (13, 18, None, 0.46, 0.81)], None),
    "alt": ("ohsu-alt", [(0, 1, None, None, 30), (1, 13, None, None, 23), (13, 18, None, None, 22)], "Children's upper limits depend on the lab method; the report's own range is best."),
    "ast": ("ohsu-ast", [(0, 0.0384, None, None, 146), (0.0384, 1, None, None, 61), (1, 7, None, None, 40), (7, 12, None, None, 33), (12, 18, None, None, 32)], "Children's upper limits depend on the lab method; the report's own range is best."),
    "alp": ("ohsu-alp", [(0, 3, None, 85, 270), (3, 11, None, 125, 445), (11, 13, "male", 170, 415), (11, 13, "female", 90, 355), (13, 15, "male", 110, 440), (13, 15, "female", 60, 195), (15, 18, "male", 55, 220), (15, 18, "female", 42, 110)], "Children and teens have much higher levels while their bones grow."),
    "tsh": ("ohsu-tsh", [(0, 0.0833, None, 0.7, 18.1), (0.0833, 1, None, 1.12, 8.21), (1, 5, None, 0.8, 6.26), (5, 10, None, 0.8, 5.4), (10, 12, None, 0.7, 4.61), (12, 18, None, 0.4, 3.98)], None),
    "vitamin_d": ("ohsu-vitd", [(0, 18, None, 20, 80)], "Under 18 this lab uses 20 to 80 ng/mL; below 20 is low."),
    "sodium": ("mlabs-sodium", [(0, 12, None, 132, 145), (12, 18, None, 136, 146)], None),
    "potassium": ("mlabs-potassium", [(0, 1, None, 3.6, 5.5), (1, 12, None, 3.3, 5.1), (12, 18, None, 3.5, 5.1)], None),
    "calcium": ("labcorp-calcium", [(0, 0.0301, None, 8.6, 10.4), (0.0301, 2, None, 9.2, 11.0), (2, 12, None, 9.1, 10.5), (12, 18, None, 8.9, 10.4)], None),
    "phosphorus": ("ohsu-phos", [(0, 0.0192, None, 4.2, 8.5), (0.0192, 2, None, 4.2, 7.0), (2, 5, None, 3.5, 6.8), (5, 8, None, 3.1, 6.3), (8, 12, None, 3.0, 6.0), (12, 14, None, 2.5, 5.0), (14, 18, None, 2.4, 4.7)], None),
}
