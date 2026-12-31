// One place for how tests, units and medicines are named on screen, so Today, a person's
// page, Records and Health always agree. Names and units come from the server
// (`display_name`, `display_unit`, `LabSeries.title`); these helpers only fall back.

/** The name to show for a record: the server's display name, else its title. */
export function labTitle(x: { title: string; display_name?: string | null }): string {
  return x.display_name || x.title;
}

const UNIT_WORDS: { [raw: string]: string } = {
  "thousand/µl": "千/µL",
  "million/µl": "百万/µL",
  "10^3/ul": "千/µL",
  "x10e3/ul": "千/µL",
  "×10e3/ul": "千/µL",
  "10*3/ul": "千/µL",
  "k/ul": "千/µL",
  "thou/ul": "千/µL",
  "10^9/l": "千/µL",
  "10^6/ul": "百万/µL",
  "x10e6/ul": "百万/µL",
  "×10e6/ul": "百万/µL",
  "10*6/ul": "百万/µL",
  "m/ul": "百万/µL",
  "10^12/l": "百万/µL",
  "uiu/ml": "µIU/mL",
  "miu/l": "mIU/L",
  "ml/min/1.73m2": "mL/min",
  "ml/min/1.73m²": "mL/min",
  "ml/min/{1.73_m2}": "mL/min",
  "mg/g creat": "mg/g",
  "mg/g{creat}": "mg/g",
  cel: "°C",
  degc: "°C",
  "[degf]": "°F",
  degf: "°F",
  "[lb_av]": "lb",
  "[in_i]": "in",
  "/min": "次/分",
  "{beats}/min": "次/分",
  "mm[hg]": "mmHg",
  "bpm": "次/分",
  hours: "小时",
  hour: "小时",
  steps: "步",
  step: "步",
};

/** FDA label text as people read it: no section numbers ("1 INDICATIONS AND USAGE"),
 *  no cross-references ("( 1.1 )", "[see Warnings and Precautions ( 5.1 )]"). */
export function labelText(text: string): string {
  return text
    .replace(/^\s*\d+(\.\d+)*\s+(INDICATIONS AND USAGE|CONTRAINDICATIONS|WARNINGS AND PRECAUTIONS|WARNINGS|DRUG INTERACTIONS|ADVERSE REACTIONS|DOSAGE AND ADMINISTRATION|USE IN SPECIFIC POPULATIONS|OVERDOSAGE)\b\s*/, "")
    .replace(/\s*\[\s*see [^\]]*\]/gi, "")
    .replace(/\(\s*\d+(\.\d+)*(\s*,\s*\d+(\.\d+)*)*\s*\)/g, "")
    .replace(/\s+([.,;:])/g, "$1")
    .replace(/\s{2,}/g, " ")
    .trim();
}

/** A passage that is really a flattened table of doses and numbers. */
export function looksLikeTable(text: string): boolean {
  const words = text.split(/\s+/).filter(Boolean);
  if (words.length < 12) return false;
  const numeric = words.filter((w) => /^[\d.,]+$/.test(w) || /^\d+(mg|mL|h)$/i.test(w)).length;
  return numeric / words.length > 0.25;
}

/** A unit people can read, when the server did not send `display_unit`. */
export function unitLabel(unit: string | null | undefined): string {
  if (!unit) return "";
  const u = unit.trim();
  const mapped = UNIT_WORDS[u.toLowerCase()];
  if (mapped) return mapped;
  return u.replace(/\bu(L|g|mol|IU)\b/g, "µ$1");
}

/** Units written straight after the number, with no space. */
const TIGHT = new Set(["%", "°F", "°C"]);

/** "259 thousand/µL", "5.7%", "98.6°F". */
export function withUnit(value: string, unit: string | null | undefined): string {
  const u = unitLabel(unit);
  if (!u) return value;
  return TIGHT.has(u) ? `${value}${u}` : `${value} ${u}`;
}

// ---------------------------------------------------------------- medicines

/** Everyday names for ingredients people know by another name. */
const PLAIN: { [ingredient: string]: string } = {
  "ferrous sulfate": "Iron",
  "ferrous gluconate": "Iron",
  "ferrous fumarate": "Iron",
  cholecalciferol: "Vitamin D",
  ergocalciferol: "Vitamin D",
  "ascorbic acid": "Vitamin C",
  cyanocobalamin: "Vitamin B12",
  "acetylsalicylic acid": "Aspirin",
  "folic acid": "Folic acid",
  levothyroxine: "Thyroid hormone",
};

const STRENGTH = /\b\d[\d,.]*\s?(?:mg|mcg|µg|g|ml|iu|units?|%)(?:\s?\/\s?(?:actuat|ml|dose|hr|h))?\b/i;
const FORM = /\b(oral|tablets?|tabs?|capsules?|caps|solution|suspension|syrup|injection|injectable|inhaler|inhalation|aerosol|metered|dose|chewable|extended[- ]release|delayed[- ]release|er|xr|sr|film[- ]coated|cream|ointment|drops?|patch)\b/gi;

function cap(s: string): string {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

/**
 * A medicine's name for a card title, and its strength when the title carried one:
 * "Ferrous sulfate 325 mg tablet" -> {name: "Iron (ferrous sulfate)", strength: "325 mg"};
 * "atenolol 25 MG Oral Tablet" -> {name: "Atenolol", strength: "25 mg"}.
 */
export function medName(title: string): { name: string; strength: string | null } {
  const brand = /\[([^\]]+)\]/.exec(title)?.[1] ?? null;
  // Approval codes ("NDA020983") and pack counts ("200 ACTUAT") mean nothing to a reader.
  let t = title
    .replace(/\[[^\]]*\]/g, " ")
    .replace(/\b(?:A?NDA|BLA)\s?\d{4,}\b/gi, " ")
    .replace(/^\s*\d+\s+ACTUAT\b/i, " ");
  const m = STRENGTH.exec(t);
  let strength: string | null = null;
  if (m) {
    const parts = /^(\d[\d,.]*)\s?([a-zµ%]+)(?:\s?\/\s?(\w+))?/i.exec(m[0].trim());
    if (parts) {
      const unit = { mg: "mg", mcg: "mcg", "µg": "mcg", g: "g", ml: "mL", iu: "IU", unit: "units", units: "units", "%": "%" }[parts[2]!.toLowerCase()] ?? parts[2]!;
      const per = parts[3] ? (parts[3].toLowerCase() === "actuat" ? " per puff" : `/${parts[3].toLowerCase()}`) : "";
      strength = `${parts[1]} ${unit}${per}`.replace(" %", "%");
    }
    t = t.replace(m[0], " ");
  }
  t = t.replace(FORM, " ").replace(/\s+/g, " ").replace(/[,\s]+$/, "").trim();
  if (!t) return { name: title, strength: null };
  const ingredient = t.toLowerCase();
  const plain = PLAIN[ingredient];
  const name = plain ? `${plain} (${ingredient})` : `${cap(t)}${brand ? ` (${brand})` : ""}`;
  return { name, strength };
}
