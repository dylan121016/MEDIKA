"""Medicine classes, and the words FDA labels use for them. Hand-made; no model.

A label rarely names every other medicine. Warfarin's label says "NSAIDs" and "SSRIs";
simvastatin's says "strong CYP3A4 inhibitors". To find what one label says about another
medicine, we search it for the other medicine's name, its brand names, and the phrases for
each class it belongs to. Every class here lists its members (RxNorm ingredient names, as
``medicines.normalise`` returns them) and the phrases, as regular expressions matched
case-insensitively on word boundaries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class MedicineClass:
    name: str  # plain words, shown to people: "NSAIDs (anti-inflammatory pain relievers)"
    phrases: tuple[str, ...]  # regex fragments as labels write them
    members: frozenset[str]


# RxNorm names that contain a comma themselves; members are otherwise comma-separated.
_COMMA_NAMES = ("insulin aspart, human", "estrogens, conjugated (usp)")


def _c(name: str, phrases: list[str], members: str) -> MedicineClass:
    found = {n for n in _COMMA_NAMES if n in members}
    for n in found:
        members = members.replace(n, "")
    rest = {m.strip() for m in members.split(",") if m.strip()}
    return MedicineClass(name, tuple(phrases), frozenset(rest | found))


CLASSES: tuple[MedicineClass, ...] = (
    _c("NSAIDs (anti-inflammatory pain relievers)",
       [r"NSAIDs?", r"non-?steroidal anti-?inflammatory(?: drugs?| agents?)?"],
       "ibuprofen, naproxen, meloxicam, diclofenac, celecoxib, indomethacin, ketorolac, "
       "nabumetone, etodolac, oxaprozin, aspirin"),
    _c("blood thinners (anticoagulants)",
       [r"anticoagulants?", r"blood[- ]thinn(?:er|ers|ing)", r"oral anticoagulants?"],
       "warfarin, apixaban, rivaroxaban, dabigatran"),
    _c("antiplatelet medicines",
       [r"antiplatelets?(?: agents?| drugs?)?", r"platelet (?:aggregation )?inhibitors?", r"P2Y12 inhibitors?"],
       "aspirin, clopidogrel, prasugrel, ticagrelor"),
    _c("SSRI antidepressants",
       [r"SSRIs?", r"selective serotonin reuptake inhibitors?"],
       "sertraline, fluoxetine, citalopram, escitalopram, paroxetine"),
    _c("SNRI antidepressants",
       [r"SNRIs?", r"serotonin (?:and )?norepinephrine reuptake inhibitors?"],
       "venlafaxine, desvenlafaxine, duloxetine"),
    _c("tricyclic antidepressants",
       [r"tricyclic antidepressants?", r"TCAs?"],
       "amitriptyline, nortriptyline, doxepin"),
    _c("antidepressants",
       [r"antidepressants?"],
       "sertraline, fluoxetine, citalopram, escitalopram, paroxetine, venlafaxine, desvenlafaxine, "
       "duloxetine, amitriptyline, nortriptyline, doxepin, bupropion, mirtazapine, trazodone, vortioxetine"),
    _c("medicines that raise serotonin",
       [r"serotonergic(?: drugs?| agents?| medications?)?"],
       "sertraline, fluoxetine, citalopram, escitalopram, paroxetine, venlafaxine, desvenlafaxine, "
       "duloxetine, amitriptyline, nortriptyline, doxepin, mirtazapine, trazodone, vortioxetine, "
       "buspirone, tramadol, fentanyl, methadone, tapentadol, sumatriptan, rizatriptan, lithium, "
       "dextromethorphan, ondansetron"),
    _c("triptans (migraine medicines)",
       [r"triptans?", r"5-?HT1 (?:receptor )?agonists?"],
       "sumatriptan, rizatriptan"),
    _c("MAO inhibitors",
       [r"MAOIs?", r"monoamine oxidase inhibitors?"],
       "selegiline, phenelzine, tranylcypromine, isocarboxazid, rasagiline, linezolid"),
    _c("opioid pain medicines",
       [r"opioids?(?: analgesics?| agonists?)?", r"opiates?", r"narcotic analgesics?"],
       "tramadol, oxycodone, hydrocodone, morphine, hydromorphone, fentanyl, methadone, "
       "buprenorphine, tapentadol, codeine, acetaminophen / hydrocodone, acetaminophen / oxycodone, "
       "acetaminophen / codeine"),
    _c("benzodiazepines",
       [r"benzodiazepines?"],
       "alprazolam, clonazepam, lorazepam, diazepam, temazepam"),
    _c("sedating medicines (CNS depressants)",
       [r"CNS depressants?", r"central nervous system (?:\(CNS\) )?depressants?", r"sedatives?",
        r"hypnotics?", r"sedative[- ]hypnotics?"],
       "alprazolam, clonazepam, lorazepam, diazepam, temazepam, zolpidem, eszopiclone, gabapentin, "
       "pregabalin, cyclobenzaprine, carisoprodol, methocarbamol, tizanidine, baclofen, hydroxyzine, "
       "diphenhydramine, promethazine, doxylamine, quetiapine, olanzapine, tramadol, oxycodone, "
       "hydrocodone, morphine, hydromorphone, fentanyl, methadone, buprenorphine, tapentadol, codeine, "
       "butalbital, meclizine, mirtazapine, trazodone"),
    _c("ACE inhibitors (blood pressure)",
       [r"ACE inhibitors?", r"angiotensin[- ]converting[- ]enzyme (?:\(ACE\) )?inhibitors?"],
       "lisinopril, benazepril, enalapril, ramipril, quinapril, hydrochlorothiazide / lisinopril, "
       "amlodipine / benazepril"),
    _c("ARBs (blood pressure)",
       [r"ARBs?", r"angiotensin (?:II )?receptor (?:blockers?|antagonists?)"],
       "losartan, valsartan, irbesartan, olmesartan, telmisartan, hydrochlorothiazide / losartan, "
       "sacubitril / valsartan"),
    _c("medicines acting on the renin-angiotensin system",
       [r"renin[- ]angiotensin(?:[- ]aldosterone)? system (?:\(RAA?S\) )?(?:inhibitors?|antagonists?|blockers?|blockade)",
        r"inhibit(?:s|ing)? the renin[- ]angiotensin(?:[- ]aldosterone)? system", r"dual blockade",
        r"RAAS inhibitors?", r"RAS (?:inhibitors?|antagonists?)"],
       "lisinopril, benazepril, enalapril, ramipril, quinapril, losartan, valsartan, irbesartan, "
       "olmesartan, telmisartan, sacubitril / valsartan, spironolactone, eplerenone"),
    _c("potassium supplements and salt substitutes",
       [r"potassium supplements?", r"potassium[- ]containing salt substitutes?", r"salt substitutes?",
        r"potassium[- ]containing (?:agents|products|medications)", r"potassium salts?",
        r"supplemental potassium"],
       "potassium chloride, potassium citrate"),
    _c("potassium-sparing diuretics",
       [r"potassium[- ]sparing diuretics?", r"aldosterone (?:receptor )?antagonists?",
        r"mineralocorticoid receptor antagonists?"],
       "spironolactone, eplerenone, triamterene"),
    _c("diuretics (water pills)",
       [r"diuretics?", r"loop diuretics?", r"thiazides?(?: diuretics?)?"],
       "furosemide, torsemide, bumetanide, hydrochlorothiazide, chlorthalidone, spironolactone, "
       "eplerenone, triamterene, hydrochlorothiazide / lisinopril, hydrochlorothiazide / losartan"),
    _c("statins (cholesterol)",
       [r"statins?", r"HMG-?CoA reductase inhibitors?"],
       "atorvastatin, simvastatin, rosuvastatin, pravastatin, lovastatin, ezetimibe / simvastatin"),
    _c("fibrates (cholesterol)",
       [r"fibrates?", r"fibric acid derivatives?"],
       "gemfibrozil, fenofibrate"),
    _c("strong CYP3A4 blockers",
       [r"(?:strong |potent |moderate )?CYP ?3A4? inhibitors?", r"inhibitors of CYP ?3A4?"],
       "clarithromycin, erythromycin, ketoconazole, fluconazole, diltiazem, verapamil"),
    _c("CYP2C19 blockers",
       [r"(?:strong |moderate )?CYP ?2C19 inhibitors?", r"inhibitors of CYP ?2C19"],
       "omeprazole, esomeprazole, fluconazole, fluoxetine, cimetidine, ticlopidine"),
    _c("CYP2D6 blockers",
       [r"(?:strong |moderate )?CYP ?2D6 inhibitors?", r"inhibitors of CYP ?2D6"],
       "fluoxetine, paroxetine, bupropion, duloxetine, terbinafine"),
    _c("medicines that speed up drug breakdown (enzyme inducers)",
       [r"(?:strong |potent )?CYP ?3A4? inducers?", r"inducers of CYP ?3A4?", r"enzyme[- ]inducing"],
       "rifampin, carbamazepine, phenytoin"),
    _c("macrolide antibiotics",
       [r"macrolides?(?: antibiotics?| antibacterials?)?"],
       "clarithromycin, erythromycin, azithromycin"),
    _c("azole antifungals",
       [r"azole antifungals?", r"azoles?"],
       "fluconazole, ketoconazole"),
    _c("fluoroquinolone antibiotics",
       [r"fluoroquinolones?", r"quinolones?"],
       "ciprofloxacin, levofloxacin, ofloxacin"),
    _c("tetracycline antibiotics",
       [r"tetracyclines?"],
       "doxycycline, minocycline"),
    _c("nitrates (chest pain medicines)",
       [r"nitrates?", r"organic nitrates?"],
       "nitroglycerin, isosorbide"),
    _c("PDE5 inhibitors (erectile dysfunction)",
       [r"PDE-?5 inhibitors?", r"phosphodiesterase(?: type)?[- ]5 (?:\(PDE5\) )?inhibitors?"],
       "sildenafil, tadalafil"),
    _c("antacids and mineral supplements",
       [r"antacids?", r"calcium supplements?", r"iron supplements?", r"(?:poly|multi)valent cations?",
        r"mineral supplements?", r"calcium[- ]containing", r"iron[- ]containing", r"magnesium[- ]containing",
        r"aluminum[- ]containing"],
       "calcium carbonate, calcium citrate, magnesium oxide, magnesium hydroxide, aluminum hydroxide, "
       "ferrous sulfate, sodium bicarbonate, sucralfate"),
    _c("proton pump inhibitors (stomach acid)",
       [r"proton pump inhibitors?", r"PPIs?"],
       "omeprazole, esomeprazole, pantoprazole, lansoprazole, rabeprazole, dexlansoprazole"),
    _c("H2 blockers (stomach acid)",
       [r"H2[- ]?(?:receptor )?(?:blockers?|antagonists?)", r"histamine H2"],
       "famotidine, cimetidine, ranitidine"),
    _c("corticosteroids (steroids)",
       [r"corticosteroids?", r"glucocorticoids?", r"systemic steroids?", r"steroid drugs?"],
       "prednisone, prednisolone, methylprednisolone, dexamethasone, hydrocortisone"),
    _c("insulin and medicines that raise insulin",
       [r"insulin secretagogues?", r"sulfonylureas?", r"insulins?"],
       "insulin glargine, insulin lispro, insulin aspart, human, glipizide, glimepiride, glyburide"),
    _c("diabetes medicines",
       [r"antidiabetic(?: agents?| drugs?| medications?)?", r"(?:oral )?hypoglycemic agents?",
        r"blood glucose[- ]lowering"],
       "metformin, glipizide, glimepiride, glyburide, pioglitazone, sitagliptin, metformin / sitagliptin, "
       "empagliflozin, dapagliflozin, canagliflozin, semaglutide, liraglutide, dulaglutide, "
       "tirzepatide, insulin glargine, insulin lispro, insulin aspart, human"),
    _c("beta blockers",
       [r"beta[- ]?(?:adrenergic )?block(?:ers?|ing agents?)", r"β-?blockers?", r"beta-adrenergic antagonists?"],
       "metoprolol, atenolol, carvedilol, propranolol, bisoprolol, nebivolol, labetalol, timolol"),
    _c("calcium channel blockers",
       [r"calcium channel (?:blockers?|antagonists?|blocking agents?)"],
       "amlodipine, nifedipine, diltiazem, verapamil, amlodipine / benazepril"),
    _c("blood pressure medicines",
       [r"antihypertensives?(?: agents?| drugs?| medications?)?", r"blood pressure[- ]lowering"],
       "lisinopril, benazepril, enalapril, ramipril, quinapril, losartan, valsartan, irbesartan, "
       "olmesartan, telmisartan, amlodipine, nifedipine, diltiazem, verapamil, metoprolol, atenolol, "
       "carvedilol, propranolol, bisoprolol, nebivolol, labetalol, hydrochlorothiazide, chlorthalidone, "
       "furosemide, spironolactone, clonidine, hydralazine, doxazosin, terazosin, prazosin, "
       "hydrochlorothiazide / lisinopril, hydrochlorothiazide / losartan, amlodipine / benazepril"),
    _c("alpha blockers",
       [r"alpha[- ]?(?:adrenergic )?blockers?", r"α-?blockers?", r"alpha-adrenergic antagonists?"],
       "doxazosin, terazosin, prazosin, tamsulosin"),
    _c("anticholinergic medicines",
       [r"anticholinergics?(?: drugs?| agents?| medications?)?", r"antimuscarinics?"],
       "oxybutynin, tolterodine, solifenacin, dicyclomine, hyoscyamine, scopolamine, diphenhydramine, "
       "amitriptyline, nortriptyline, doxepin"),
    _c("antipsychotics",
       [r"antipsychotics?(?: drugs?| agents?)?", r"neuroleptics?"],
       "quetiapine, olanzapine, risperidone, aripiprazole, haloperidol, lurasidone, ziprasidone, "
       "clozapine, paliperidone"),
    _c("medicines that can affect heart rhythm (QT prolongation)",
       [r"(?:drugs|medications|agents) (?:that|known to) prolong (?:the )?QT", r"QT[- ]prolonging",
        r"prolong the QTc? interval"],
       "citalopram, escitalopram, ondansetron, amiodarone, azithromycin, clarithromycin, erythromycin, "
       "levofloxacin, ciprofloxacin, haloperidol, quetiapine, ziprasidone, methadone, "
       "hydroxychloroquine, fluconazole"),
    _c("stimulants",
       [r"CNS stimulants?", r"amphetamines?", r"sympathomimetics?(?: amines?| agents?| drugs?)?"],
       "amphetamine, dextroamphetamine, methylphenidate, lisdexamfetamine, pseudoephedrine, phenylephrine"),
    _c("decongestants",
       [r"(?:nasal )?decongestants?"],
       "pseudoephedrine, phenylephrine, oxymetazoline"),
    _c("seizure medicines",
       [r"anti-?epileptics?(?: drugs?)?", r"anticonvulsants?", r"antiseizure"],
       "lamotrigine, levetiracetam, carbamazepine, phenytoin, valproate, topiramate, oxcarbazepine, "
       "zonisamide, lacosamide, gabapentin, pregabalin"),
    _c("thyroid hormones",
       [r"thyroid hormones?(?: products?)?"],
       "levothyroxine, liothyronine, thyroid (usp)"),
    _c("hormonal birth control and estrogens",
       [r"(?:oral|hormonal) contraceptives?", r"estrogens?(?:-containing)?", r"birth control pills?"],
       "ethinyl estradiol / norethindrone, ethinyl estradiol / levonorgestrel, estradiol, "
       "estrogens, conjugated (usp), drospirenone, levonorgestrel, norethindrone"),
    _c("medicines that weaken the immune system",
       [r"immunosuppressants?(?: agents?| drugs?)?", r"immunosuppressive (?:agents?|drugs?|therapy)"],
       "tacrolimus, cyclosporine, azathioprine, mycophenolate mofetil, methotrexate, adalimumab, "
       "etanercept, prednisone"),
    _c("digoxin-type heart medicines",
       [r"digitalis(?: glycosides?)?", r"cardiac glycosides?"],
       "digoxin"),
    _c("xanthine oxidase inhibitors (gout)",
       [r"xanthine oxidase inhibitors?"],
       "allopurinol, febuxostat"),
    _c("antifolate medicines",
       [r"antifolates?(?: drugs?| agents?)?", r"folate antagonists?", r"folic acid antagonists?",
        r"dihydrofolate reductase inhibitors?"],
       "trimethoprim, sulfamethoxazole / trimethoprim, methotrexate"),
    _c("sulfonamide antibiotics (sulfa drugs)",
       [r"sulfonamides?(?: antibiotics?| antibacterials?)?", r"sulfa drugs?"],
       "sulfamethoxazole / trimethoprim"),
    _c("penicillin antibiotics",
       [r"penicillins?(?: antibiotics?)?"],
       "amoxicillin, amoxicillin / clavulanate, penicillin v"),
    _c("antihistamines",
       [r"antihistamines?"],
       "cetirizine, levocetirizine, loratadine, fexofenadine, diphenhydramine, hydroxyzine, "
       "chlorpheniramine, brompheniramine, doxylamine, meclizine, promethazine"),
    _c("muscle relaxants",
       [r"(?:skeletal )?muscle relaxants?"],
       "cyclobenzaprine, carisoprodol, methocarbamol, tizanidine, baclofen"),
)


def classes_of(ingredient: str) -> list[MedicineClass]:
    parts = {p.strip() for p in ingredient.split(" / ")} | {ingredient}
    return [c for c in CLASSES if c.members & parts]


@lru_cache(maxsize=4096)
def phrase_regex(phrase: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w-]){phrase}(?![\w-])", re.I)
