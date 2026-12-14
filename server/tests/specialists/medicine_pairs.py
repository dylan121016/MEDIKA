"""20 well-known interacting pairs (what a pharmacist would flag) and 10 pairs with no
known clinically important interaction. Written before looking at any passage."""
POSITIVE = [
    ("warfarin", "ibuprofen", "bleeding"),
    ("sertraline", "tramadol", "serotonin syndrome / seizures"),
    ("lisinopril", "potassium chloride", "high potassium"),
    ("simvastatin", "clarithromycin", "muscle damage (CYP3A4), contraindicated"),
    ("sildenafil", "nitroglycerin", "low blood pressure, contraindicated"),
    ("methotrexate", "trimethoprim", "bone marrow toxicity"),
    ("clopidogrel", "omeprazole", "less antiplatelet effect"),
    ("warfarin", "fluconazole", "higher INR, bleeding"),
    ("lithium", "lisinopril", "lithium toxicity"),
    ("spironolactone", "potassium chloride", "high potassium"),
    ("digoxin", "amiodarone", "digoxin toxicity"),
    ("levothyroxine", "calcium carbonate", "less absorption"),
    ("ciprofloxacin", "tizanidine", "low blood pressure, sedation, contraindicated"),
    ("allopurinol", "azathioprine", "bone marrow toxicity"),
    ("oxycodone", "alprazolam", "breathing depression (boxed warning)"),
    ("apixaban", "aspirin", "bleeding"),
    ("sumatriptan", "sertraline", "serotonin syndrome"),
    ("rosuvastatin", "gemfibrozil", "muscle damage"),
    ("doxycycline", "ferrous sulfate", "less absorption"),
    ("fluoxetine", "tramadol", "serotonin syndrome / seizures"),
]
NEGATIVE = [
    ("amoxicillin", "cetirizine"),
    ("acetaminophen", "amoxicillin"),
    ("lisinopril", "cetirizine"),
    ("metformin", "loratadine"),
    ("omeprazole", "cetirizine"),
    ("levothyroxine", "amoxicillin"),
    ("atorvastatin", "famotidine"),
    ("montelukast", "fluticasone"),
    ("amlodipine", "cetirizine"),
    ("sertraline", "loratadine"),
]

# Held-out: written after the first run, before any change made because of it.
HELDOUT_POSITIVE = [
    ("warfarin", "aspirin", "bleeding"),
    ("lisinopril", "spironolactone", "high potassium"),
    ("sildenafil", "doxazosin", "low blood pressure (alpha blockers)"),
    ("alprazolam", "ketoconazole", "contraindicated (CYP3A)"),
    ("citalopram", "omeprazole", "higher citalopram level (CYP2C19)"),
    ("levothyroxine", "omeprazole", "less absorption (PPIs)"),
    ("phenytoin", "fluconazole", "higher phenytoin level"),
    ("carbamazepine", "ethinyl estradiol / norethindrone", "birth control may fail"),
    ("diltiazem", "simvastatin", "muscle damage (dose limit)"),
    ("ibuprofen", "lisinopril", "kidney function, less blood pressure effect"),
    ("prednisone", "ibuprofen", "stomach bleeding"),
    ("ciprofloxacin", "calcium carbonate", "less absorption"),
]
HELDOUT_NEGATIVE = [
    ("amoxicillin", "loratadine"),
    ("famotidine", "cetirizine"),
    ("montelukast", "cetirizine"),
    ("acetaminophen", "cetirizine"),
    ("levothyroxine", "montelukast"),
]
