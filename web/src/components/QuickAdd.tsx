// "Add by hand": one short form per kind of record, for the things people want to note down
// quickly (a new medicine, today's blood pressure, an allergy). Saves through POST /api/records;
// the server files measurements into the right series and works out flags in code.

import { useEffect, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { HealthRecord, RecordCreate, RecordPatch } from "../api/types";
import { useApp, type QuickAddKind } from "../app/state";
import { labTitle } from "../lib/labels";
import { ageParts, firstName, isoDate, possessive, today } from "../lib/format";
import { errorWords, toApiError } from "../lib/hooks";
import { Icon, type IconName } from "./Icon";
import { Button, Field, Segmented, Select, Sheet, TextArea, TextInput } from "./ui";

export const QUICK_KINDS: { kind: QuickAddKind; label: string; icon: IconName; title: string }[] = [
  { kind: "medication", label: "Medicine", icon: "medicines", title: "Add a medicine" },
  { kind: "measurement", label: "Measurement", icon: "health", title: "Add a measurement" },
  { kind: "condition", label: "Condition", icon: "clipboard", title: "Add a condition" },
  { kind: "allergy", label: "Allergy", icon: "allergy", title: "Add an allergy" },
  { kind: "immunization", label: "Vaccine", icon: "syringe", title: "Add a vaccine" },
  { kind: "note", label: "Note", icon: "note", title: "Add a note" },
];

type Measure = "bp" | "weight" | "temperature" | "glucose";

/** Plausible limits, so a typo ("1200" for 120) is caught before it lands in a trend. */
const LIMITS: { [k: string]: [number, number] } = {
  sys: [50, 300],
  dia: [20, 200],
  lb: [1, 1000],
  kg: [0.5, 450],
  "°F": [86, 113],
  "°C": [30, 45],
  "mg/dL": [10, 1000],
};

/** A typed number: "1,500" is fifteen hundred, "1,5" is one and a half, "1.5" too. */
export function num(v: string): number | null {
  const t = v.trim().replace(/\s/g, "");
  if (!t) return null;
  let s = t;
  if (/^\d{1,3}(,\d{3})+(\.\d+)?$/.test(t)) s = t.replace(/,/g, "");
  else if (/^\d+,\d+$/.test(t)) s = t.replace(",", ".");
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

/** Weights that are possible but unusual for an adult: asked about before saving. */
const ADULT_WEIGHT: { [unit: string]: [number, number] } = { lb: [66, 660], kg: [30, 300] };

export function oddAdultWeight(v: number, unit: string, ageYears: number | null): boolean {
  const r = ADULT_WEIGHT[unit];
  return !!r && (ageYears === null || ageYears >= 18) && (v < r[0] || v > r[1]);
}

function inRange(v: number | null, key: string): boolean {
  const l = LIMITS[key];
  return v !== null && (!l || (v >= l[0] && v <= l[1]));
}

/** Outside what add by hand accepts for this unit, or simply enormous: worth a second look. */
export function unusualValue(v: number, unit: string | null | undefined): boolean {
  if (Math.abs(v) >= 1_000_000) return true;
  const l = unit ? LIMITS[unit] : undefined;
  return !!l && (v < l[0] || v > l[1]);
}

/** A blood pressure reading, or what is wrong with it in plain words. */
export function checkBloodPressure(top: string, bottom: string): { sys: number; dia: number } | string {
  const sys = num(top);
  const dia = num(bottom);
  if (sys === null || dia === null) return "Enter both numbers, for example 120 over 80.";
  if (!inRange(sys, "sys")) return `The top number is usually between ${LIMITS.sys![0]} and ${LIMITS.sys![1]}. Check it and try again.`;
  if (!inRange(dia, "dia")) return `The bottom number is usually between ${LIMITS.dia![0]} and ${LIMITS.dia![1]}. Check it and try again.`;
  if (sys <= dia) return "The top number should be higher than the bottom number, for example 120 over 80.";
  return { sys, dia };
}

/** Which short form edits a record; "other" is a plain title, value and note form. */
type FormKind = QuickAddKind | "other";

function measureOf(r: HealthRecord): Measure | null {
  if (r.kind !== "vital") return null;
  if (typeof r.detail?.diastolic === "number" || /blood pressure/i.test(r.title)) return "bp";
  if (/weight/i.test(r.title)) return "weight";
  if (/temp/i.test(r.title)) return "temperature";
  if (/sugar|glucose/i.test(r.title)) return "glucose";
  return null;
}

function formKindOf(r: HealthRecord): FormKind {
  if (["medication", "condition", "allergy", "immunization", "note"].includes(r.kind)) return r.kind as QuickAddKind;
  return measureOf(r) ? "measurement" : "other";
}

const str = (v: unknown) => (v == null ? "" : String(v));

export function QuickAddSheet() {
  const { quickAdd, openQuickAdd, members, focusId, settings, toast, openPanel, dataChanged } = useApp();
  const editing = quickAdd?.record ?? null;
  const kind: FormKind = editing ? formKindOf(editing) : quickAdd?.kind ?? "medication";
  const meta = QUICK_KINDS.find((k) => k.kind === kind);
  const sheetTitle = editing ? `Edit ${labTitle(editing)}` : meta!.title;
  const metric = settings?.units === "metric";

  const [memberId, setMemberId] = useState("");
  const [name, setName] = useState("");
  const [a, setA] = useState(""); // dose, reaction, systolic, value, place
  const [b, setB] = useState(""); // how often, diastolic
  const [c, setC] = useState(""); // what it is for, severity
  const [date, setDate] = useState(isoDate(today()));
  const [measure, setMeasure] = useState<Measure>("bp");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [okOdd, setOkOdd] = useState<string | null>(null); // an unusual value the person confirmed

  useEffect(() => {
    if (!quickAdd) return;
    setError(null);
    const r = quickAdd.record;
    if (r) {
      const d = r.detail ?? {};
      setMemberId(r.member_id);
      setDate(r.occurred_at ? r.occurred_at.slice(0, 10) : "");
      setMeasure(measureOf(r) ?? "bp");
      setName(r.kind === "note" && r.summary?.startsWith(r.title) ? "" : r.title);
      setA(
        r.kind === "medication" ? str(d.dose)
        : r.kind === "allergy" ? str(d.reaction)
        : r.kind === "immunization" ? str(r.provider)
        : r.kind === "note" ? str(r.summary)
        : str(r.value_num ?? r.value_text),
      );
      setB(r.kind === "medication" ? str(d.frequency) : str(d.diastolic));
      setC(r.kind === "medication" ? str(d.reason) : r.kind === "allergy" ? str(d.severity) : str(r.summary));
      return;
    }
    setMemberId(quickAdd.memberId ?? focusId ?? members[0]?.id ?? "");
    setName("");
    setA("");
    setB("");
    setC("");
    setDate(isoDate(today()));
    setMeasure("bp");
  }, [quickAdd]); // eslint-disable-line react-hooks/exhaustive-deps

  const close = () => openQuickAdd(null);
  const who = members.find((m) => m.id === memberId);
  const whose = who ? (who.relation?.toLowerCase() === "me" ? "your" : possessive(firstName(who.name))) : "";

  // Editing keeps the unit the reading was saved in.
  const editUnit = editing && measureOf(editing) ? editing.unit : null;
  const weightUnit = editUnit && measure === "weight" ? editUnit : metric ? "kg" : "lb";
  const tempUnit = editUnit && measure === "temperature" ? editUnit : metric ? "°C" : "°F";

  /** The record to send, or an error in plain words. */
  const build = (): RecordCreate | string => {
    if (!memberId) return "Choose who this is for.";
    const base = { member_id: memberId, occurred_at: date || null };
    switch (kind) {
      case "medication":
        if (!name.trim()) return "Add the medicine's name, as it is on the box or label.";
        return {
          ...base,
          kind: "medication",
          title: name.trim(),
          status: "active",
          detail: Object.fromEntries(
            Object.entries({ dose: a.trim(), frequency: b.trim(), reason: c.trim() }).filter(([, v]) => v),
          ),
        };
      case "measurement": {
        if (measure === "bp") {
          const bp = checkBloodPressure(a, b);
          if (typeof bp === "string") return bp;
          return { ...base, kind: "vital", title: "Blood pressure", value_num: bp.sys, unit: "mmHg", detail: { diastolic: bp.dia } };
        }
        const v = num(a);
        const unit = measure === "weight" ? weightUnit : measure === "temperature" ? tempUnit : "mg/dL";
        if (!inRange(v, unit)) return `That number does not look right for ${measure === "glucose" ? "blood sugar" : measure} in ${unit}.`;
        if (measure === "weight" && oddAdultWeight(v!, unit, ageParts(who?.birth_date)?.years ?? null) && okOdd !== `${v}${unit}`) {
          setOkOdd(`${v}${unit}`);
          return `${v} ${unit} is unusual for an adult. Check the number, or press Save again to keep it.`;
        }
        const title = measure === "weight" ? "Weight" : measure === "temperature" ? "Body temperature" : "Blood sugar";
        return { ...base, kind: "vital", title, value_num: v, unit };
      }
      case "condition":
        if (!name.trim()) return "Add the condition's name.";
        return { ...base, kind: "condition", title: name.trim(), status: "active" };
      case "allergy":
        if (!name.trim()) return "Say what they are allergic to.";
        return {
          ...base,
          kind: "allergy",
          title: name.trim(),
          status: "active",
          detail: Object.fromEntries(Object.entries({ reaction: a.trim(), severity: c }).filter(([, v]) => v)),
        };
      case "immunization":
        if (!name.trim()) return "Add the vaccine's name.";
        return { ...base, kind: "immunization", title: name.trim(), status: "completed", provider: a.trim() || null };
      case "note": {
        const text = a.trim();
        if (!text) return "Write the note first.";
        const first = text.split("\n")[0]!.trim();
        return { ...base, kind: "note", title: name.trim() || (first.length > 60 ? first.slice(0, 57) + "…" : first), summary: text };
      }
      case "other": {
        if (!name.trim()) return "Add a name.";
        const r = editing!;
        const v = a.trim();
        const n = num(v);
        const value = r.value_num != null || (n !== null && r.value_text == null)
          ? { value_num: v ? n : null, value_text: v && n === null ? v : r.value_text ?? null }
          : { value_text: v || null };
        if (v && r.value_num != null && n === null) return "The value should be a number.";
        return { ...base, kind: r.kind, title: name.trim(), summary: c.trim() || null, ...value };
      }
    }
  };

  /** Editing: only what the form shows, merged over what the record already had. */
  const toPatch = (r: RecordCreate, rec: HealthRecord): RecordPatch => {
    const detail = { ...(rec.detail ?? {}) };
    for (const k of ["dose", "frequency", "reason", "reaction", "severity", "diastolic"]) {
      if (r.detail && k in r.detail) detail[k] = r.detail[k];
      else if ((kind === "medication" && ["dose", "frequency", "reason"].includes(k)) || (kind === "allergy" && ["reaction", "severity"].includes(k))) delete detail[k];
    }
    const { member_id, title, summary, occurred_at, value_num, value_text, unit, provider } = r;
    const patch: RecordPatch = { member_id, title, occurred_at, detail };
    if (summary !== undefined) patch.summary = summary;
    if (value_num !== undefined) patch.value_num = value_num;
    if (value_text !== undefined) patch.value_text = value_text;
    if (unit !== undefined) patch.unit = unit;
    if (provider !== undefined) patch.provider = provider;
    if (title === rec.title) delete patch.title; // keep the server's display name when unchanged
    return patch;
  };

  const save = async () => {
    const r = build();
    if (typeof r === "string") return setError(r);
    setBusy(true);
    setError(null);
    try {
      if (editing) {
        const rec = await api.updateRecord(editing.id, toPatch(r, editing));
        close();
        dataChanged();
        const moved = rec.member_id !== editing.member_id;
        toast(moved ? `Moved to ${whose} records` : "Saved", { label: "Open", run: () => openPanel({ kind: "record", id: rec.id, label: rec.title }) });
        return;
      }
      const rec = await api.createRecord(r);
      close();
      dataChanged();
      toast(`Added to ${whose} records`, { label: "Open", run: () => openPanel({ kind: "record", id: rec.id, label: rec.title }) });
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };

  const fields: ReactNode = (() => {
    switch (kind) {
      case "medication":
        return (
          <>
            <Field label="Medicine">{(id) => <TextInput id={id} value={name} onChange={(e) => setName(e.target.value)} placeholder="Amoxicillin" data-autofocus />}</Field>
            <div className="form-row">
              <Field label="Dose" hint="Optional">{(id, d) => <TextInput id={id} aria-describedby={d} value={a} onChange={(e) => setA(e.target.value)} placeholder="250 mg" />}</Field>
              <Field label="How often" hint="Optional">{(id, d) => <TextInput id={id} aria-describedby={d} value={b} onChange={(e) => setB(e.target.value)} placeholder="Three times a day" />}</Field>
            </div>
            <Field label="What it is for" hint="Optional">{(id, d) => <TextInput id={id} aria-describedby={d} value={c} onChange={(e) => setC(e.target.value)} placeholder="Ear infection" />}</Field>
          </>
        );
      case "measurement":
        return (
          <>
            <Segmented
              label="What you measured"
              value={measure}
              onChange={(v) => {
                setMeasure(v);
                setA("");
                setB("");
              }}
              options={[
                { value: "bp", label: "Blood pressure" },
                { value: "weight", label: "Weight" },
                { value: "temperature", label: "Temperature" },
                { value: "glucose", label: "Blood sugar" },
              ]}
            />
            {measure === "bp" ? (
              <div className="form-row">
                <Field label="Top number" hint="Systolic, mmHg">{(id, d) => <TextInput id={id} aria-describedby={d} inputMode="numeric" value={a} onChange={(e) => setA(e.target.value)} placeholder="120" data-autofocus />}</Field>
                <Field label="Bottom number" hint="Diastolic, mmHg">{(id, d) => <TextInput id={id} aria-describedby={d} inputMode="numeric" value={b} onChange={(e) => setB(e.target.value)} placeholder="80" />}</Field>
              </div>
            ) : (
              <Field label={measure === "weight" ? `Weight in ${weightUnit}` : measure === "temperature" ? `Temperature in ${tempUnit}` : "Blood sugar in mg/dL"}>
                {(id) => (
                  <TextInput
                    id={id}
                    inputMode="decimal"
                    value={a}
                    onChange={(e) => setA(e.target.value)}
                    placeholder={measure === "weight" ? (metric ? "64.5" : "142") : measure === "temperature" ? (metric ? "37.8" : "100.2") : "105"}
                    data-autofocus
                    className="input-short num"
                  />
                )}
              </Field>
            )}
          </>
        );
      case "condition":
        return <Field label="Condition">{(id) => <TextInput id={id} value={name} onChange={(e) => setName(e.target.value)} placeholder="Asthma" data-autofocus />}</Field>;
      case "allergy":
        return (
          <>
            <Field label="Allergic to">{(id) => <TextInput id={id} value={name} onChange={(e) => setName(e.target.value)} placeholder="Penicillin, peanuts, bee stings…" data-autofocus />}</Field>
            <div className="form-row">
              <Field label="What happens" hint="Optional">{(id, d) => <TextInput id={id} aria-describedby={d} value={a} onChange={(e) => setA(e.target.value)} placeholder="Hives" />}</Field>
              <Field label="How bad" hint="Optional">
                {(id, d) => (
                  <Select id={id} aria-describedby={d} value={c} onChange={(e) => setC(e.target.value)}>
                    <option value="">Not sure</option>
                    <option value="Mild">Mild</option>
                    <option value="Moderate">Moderate</option>
                    <option value="Severe">Severe</option>
                  </Select>
                )}
              </Field>
            </div>
          </>
        );
      case "immunization":
        return (
          <>
            <Field label="Vaccine">{(id) => <TextInput id={id} value={name} onChange={(e) => setName(e.target.value)} placeholder="Flu vaccine" data-autofocus />}</Field>
            <Field label="Where" hint="Optional">{(id, d) => <TextInput id={id} aria-describedby={d} value={a} onChange={(e) => setA(e.target.value)} placeholder="Pharmacy or clinic" />}</Field>
          </>
        );
      case "note":
        return (
          <>
            <Field label="Note">{(id) => <TextArea id={id} rows={5} value={a} onChange={(e) => setA(e.target.value)} placeholder="Cough worse at night, no fever. Using the inhaler twice a day." data-autofocus />}</Field>
            <Field label="Title" hint="Optional. The first line is used otherwise.">{(id, d) => <TextInput id={id} aria-describedby={d} value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          </>
        );
      case "other":
        return (
          <>
            <Field label="Name">{(id) => <TextInput id={id} value={name} onChange={(e) => setName(e.target.value)} data-autofocus />}</Field>
            {editing && (editing.value_num != null || editing.value_text) ? (
              <Field label={editing.unit ? `Value in ${editing.display_unit || editing.unit}` : "Value"}>
                {(id) => <TextInput id={id} value={a} onChange={(e) => setA(e.target.value)} className={editing.value_num != null ? "input-short num" : undefined} inputMode={editing.value_num != null ? "decimal" : undefined} />}
              </Field>
            ) : null}
            <Field label="Notes" hint="Optional">{(id, d) => <TextArea id={id} aria-describedby={d} rows={3} value={c} onChange={(e) => setC(e.target.value)} />}</Field>
          </>
        );
    }
  })();

  return (
    <Sheet open={!!quickAdd} onClose={close} title={sheetTitle} subtitle={editing ? "Changes are saved on this Mac. The original file is not changed." : "Saved on this Mac, with the rest of their records."}>
      <form
        className="quick-add stack"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <Field label="For">
          {(id) => (
            <Select id={id} value={memberId} onChange={(e) => setMemberId(e.target.value)}>
              {members.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {fields}
        <Field label={kind === "medication" ? "Started" : kind === "condition" ? "Since" : "Date"}>
          {(id) => <TextInput id={id} type="date" value={date} max={isoDate(today())} onChange={(e) => setDate(e.target.value)} className="input-date" />}
        </Field>
        {error ? (
          <p className="field-hint field-hint-error" role="alert">
            {error}
          </p>
        ) : null}
        <div className="form-actions">
          <Button variant="quiet" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" busy={busy}>
            Save
          </Button>
        </div>
      </form>
    </Sheet>
  );
}

/** A row of small buttons: "Add by hand: Medicine, Measurement, …". */
export function QuickAddRow({ memberId }: { memberId?: string | null }) {
  const { openQuickAdd } = useApp();
  return (
    <div className="quick-row" role="group" aria-label="Add by hand">
      <span className="quick-row-label">Add by hand</span>
      {QUICK_KINDS.map((k) => (
        <button key={k.kind} type="button" className="quick-chip" onClick={() => openQuickAdd({ kind: k.kind, memberId })}>
          <Icon name={k.icon} size={15} />
          {k.label}
        </button>
      ))}
    </div>
  );
}
