// A fetch shim that answers every /api request from an in-memory synthetic family, so the
// interface can be built and screenshotted while the server is being written. Enabled only
// by VITE_MOCK=1 (see main.tsx); never part of the production build.
//
// Scenarios (add ?mock=<name> to the URL; it sticks for the tab):
//   full         the family, everything ready (default)
//   fresh        first launch: no agreement, nobody added, nothing downloaded
//   setup        mid-setup: agreement done, family added, files dropped and waiting (owner P1)
//   downloading  the family, with the first download still running
//   empty        onboarded, just you, no records yet
//   offline      the family, but nothing downloaded and no download running
//   broken       the family, but records and overviews fail (error states)

import type {
  AnswerCard,
  Conversation,
  Emergency,
  HealthRecord,
  Import,
  LabPoint,
  LabSeries,
  Member,
  Message,
  ModelStatus,
  Overview,
  RecordKind,
  SourceRef,
  TimelineMonth,
  Visit,
} from "../api/types";
import {
  REFERENCES,
  SUGGESTIONS,
  TODAY,
  makeConversations,
  makeImports,
  makeMembers,
  makeModels,
  makeRecords,
  makeSettings,
  makeVisits,
} from "./data";
import { labPreviewSvg, xrayPreviewSvg } from "./previews";

type Scenario = "full" | "fresh" | "setup" | "downloading" | "notstarted" | "empty" | "offline" | "broken";

const now = () => new Date().toISOString().replace(/\.\d+Z$/, "Z");
let idSeq = 100;
const newId = (p: string) => `${p}_${(idSeq++).toString(36)}`;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ---------------------------------------------------------------- state

function pickScenario(): Scenario {
  const url = new URL(window.location.href);
  const fromUrl = url.searchParams.get("mock") as Scenario | null;
  if (fromUrl) sessionStorage.setItem("haven.mock", fromUrl);
  return (fromUrl ?? (sessionStorage.getItem("haven.mock") as Scenario | null) ?? "full") as Scenario;
}

const scenario = pickScenario();
const fast = new URL(window.location.href).searchParams.has("fast");

type MModel = ModelStatus;

const db = {
  consent: scenario !== "fresh",
  onboarding: scenario !== "fresh" && scenario !== "setup",
  members: [] as Member[],
  records: [] as HealthRecord[],
  visits: [] as Visit[],
  imports: [] as Import[],
  conversations: [] as { conversation: Conversation; messages: Message[] }[],
  settings: makeSettings(),
  models: makeModels(scenario === "full" || scenario === "empty" || scenario === "broken") as MModel[],
  uploads: new Map<string, Blob>(),
  locks: new Map<string, string>(),
  unlocked: new Set<string>(),
};

if (scenario === "full" || scenario === "setup" || scenario === "downloading" || scenario === "notstarted" || scenario === "offline" || scenario === "broken") {
  db.members = makeMembers();
  db.records = makeRecords();
  db.visits = makeVisits();
  db.imports = makeImports();
  db.conversations = makeConversations();
}
if (scenario === "empty") db.members = [makeMembers()[0]!];
if (scenario === "downloading") {
  // 64 GB Mac after L10: the recommended main model, part way.
  const m = db.models.find((x) => x.id === "medgemma-2-26b-q8_0")!;
  m.state = "downloading";
  m.progress = 0.62;
  m.message = "17.2 of 27.7 GB, about 4 minutes left";
}
if (scenario === "full") {
  // Dev has a passcode in the full family, to show the soft lock.
  db.locks.set("m_dev", "1234");
}

// ---------------------------------------------------------------- hubs for long-lived streams

type Listener = (event: string, data: unknown) => void;
const hubs = { model: new Set<Listener>(), import: new Set<Listener>() };
const publish = (hub: keyof typeof hubs, data: unknown) => hubs[hub].forEach((l) => l(hub, data));

// ---------------------------------------------------------------- responses

function json(data: unknown, status = 200): Response {
  if (status === 204) return new Response(null, { status });
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}
function err(status: number, code: string, message: string): Response {
  return json({ error: { code, message } }, status);
}

type Frame = [event: string, data: unknown, delayMs?: number];

function sse(produce: (emit: (e: string, d: unknown) => void, signal: AbortSignal) => Promise<void>, outer?: AbortSignal | null): Response {
  const ctrl = new AbortController();
  outer?.addEventListener("abort", () => ctrl.abort());
  const enc = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      const emit = (event: string, data: unknown) => {
        if (ctrl.signal.aborted) return;
        try {
          controller.enqueue(enc.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
        } catch {
          ctrl.abort();
        }
      };
      produce(emit, ctrl.signal)
        .catch(() => {})
        .finally(() => {
          try {
            controller.close();
          } catch {
            // already closed
          }
        });
    },
    cancel() {
      ctrl.abort();
    },
  });
  return new Response(stream, { headers: { "Content-Type": "text/event-stream" } });
}

async function play(frames: Frame[], emit: (e: string, d: unknown) => void, signal: AbortSignal) {
  for (const [e, d, delay] of frames) {
    if (signal.aborted) return;
    if (delay) await sleep(fast ? Math.min(delay, 5) : delay);
    emit(e, d);
  }
}

function tokens(text: string, perWordMs = 18): Frame[] {
  const parts = text.match(/\S+\s*|\s+/g) ?? [];
  return parts.map((p) => ["token", { text: p }, perWordMs] as Frame);
}

// ---------------------------------------------------------------- derived views

const visibleMember = (id: string | null | undefined) => {
  if (!id) return true;
  return !(db.locks.has(id) && !db.unlocked.has(id));
};

function memberOut(m: Member): Member {
  const has = db.locks.has(m.id);
  return { ...m, locked: has, unlocked: has && db.unlocked.has(m.id) };
}

function seriesKey(r: HealthRecord): string {
  return (r.code || r.title.toLowerCase().replace(/[^a-z0-9]+/g, "-")).replace(/^-|-$/g, "");
}

function labSeries(memberId: string, kind: RecordKind): LabSeries[] {
  const groups = new Map<string, HealthRecord[]>();
  for (const r of db.records) {
    if (r.member_id !== memberId || r.kind !== kind || (r.value_num == null && !r.value_text)) continue;
    if (r.reviewed === false) continue;
    const k = seriesKey(r);
    groups.set(k, [...(groups.get(k) ?? []), r]);
  }
  return [...groups.entries()].map(([key, rs]) => {
    rs.sort((a, b) => (a.occurred_at ?? "").localeCompare(b.occurred_at ?? ""));
    const points: LabPoint[] = rs.map((r) => ({
      date: (r.occurred_at ?? "").slice(0, 10),
      value: r.value_num ?? null,
      text: r.value_num == null ? r.value_text ?? null : null,
      value2: typeof r.detail.diastolic === "number" ? r.detail.diastolic : null,
      flag: r.flag ?? null,
      record_id: r.id,
      ref_low: r.ref_low, ref_high: r.ref_high, provider: r.provider, source: r.source,
      original_unit: r.unit, original_value: r.value_num, test_code: r.code,
      range_source: r.ref_low != null || r.ref_high != null ? "record" : null,
      // Stands in for the server's plain-words notes (e.g. a low resting pulse).
      note: r.code === "40443-4" && (r.value_num ?? 99) < 62 ? "Lower than most adults. Common in people who exercise regularly." : null,
    }));
    const last = rs[rs.length - 1]!;
    return {
      key,
      title: last.title,
      code: last.code ?? null,
      unit: last.unit ?? null,
      display_unit: last.unit ?? null,
      latest: points[points.length - 1]!,
      note: points[points.length - 1]!.note ?? null,
      ref_low: last.ref_low ?? null,
      ref_high: last.ref_high ?? null,
      points,
      count: points.length,
    };
  });
}

function ageOf(birth?: string | null): { age: number | null; months: number | null } {
  if (!birth) return { age: null, months: null };
  const [y, m, d] = birth.split("-").map(Number);
  const [ty, tm, td] = TODAY.split("-").map(Number);
  let months = (ty! - y!) * 12 + (tm! - m!);
  if (td! < d!) months -= 1;
  return { age: Math.floor(months / 12), months };
}

function overview(memberId: string): Overview {
  const m = db.members.find((x) => x.id === memberId)!;
  const mine = db.records.filter((r) => r.member_id === memberId && r.reviewed !== false);
  const by = (k: RecordKind) => mine.filter((r) => r.kind === k).sort((a, b) => (b.occurred_at ?? "").localeCompare(a.occurred_at ?? ""));
  const vitals: { [t: string]: HealthRecord } = {};
  for (const v of by("vital")) if (!vitals[v.title]) vitals[v.title] = v;
  const counts: { [k: string]: number } = {};
  for (const r of mine) counts[r.kind] = (counts[r.kind] ?? 0) + 1;
  const upcoming = db.visits
    .filter((v) => v.member_id === memberId && (v.visit_date ?? "") >= TODAY)
    .sort((a, b) => (a.visit_date ?? "").localeCompare(b.visit_date ?? ""))[0];
  const { age, months } = ageOf(m.birth_date);
  return {
    member: memberOut(m),
    age,
    age_months: months,
    conditions: by("condition").filter((r) => r.status === "active"),
    medications: by("medication").filter((r) => r.status === "active"),
    allergies: by("allergy"),
    recent_labs: by("lab").slice(0, 10),
    vitals,
    immunizations: by("immunization"),
    upcoming_visit: upcoming ?? null,
    counts,
  };
}

function timeline(memberId: string, kinds?: string[]): TimelineMonth[] {
  const rs = db.records
    .filter((r) => r.member_id === memberId && (!kinds?.length || kinds.includes(r.kind)) && r.reviewed !== false)
    .sort((a, b) => (b.occurred_at ?? "").localeCompare(a.occurred_at ?? ""));
  const months = new Map<string, HealthRecord[]>();
  for (const r of rs) {
    const k = (r.occurred_at ?? "").slice(0, 7) || "undated";
    months.set(k, [...(months.get(k) ?? []), r]);
  }
  return [...months.entries()].map(([month, items]) => ({ month, items }));
}

// ---------------------------------------------------------------- ask

function sourcesFor(memberId: string | null, words: string): SourceRef[] {
  const pool = db.records.filter((r) => (!memberId || r.member_id === memberId) && r.reviewed !== false);
  const w = words.toLowerCase();
  const hits = pool.filter((r) => w.split(/\W+/).some((t) => t.length > 3 && r.title.toLowerCase().includes(t)));
  return (hits.length ? hits : pool.slice(0, 3)).slice(0, 6).map((r) => ({ record_id: r.id, label: r.title, kind: r.kind, date: r.occurred_at?.slice(0, 10) }));
}

function emergencyFor(text: string): Emergency | null {
  const t = text.toLowerCase();
  if (/(kill myself|end my life|suicid|self.?harm|hurt myself)/.test(t)) {
    return {
      level: "emergency",
      headline: "You deserve support right now",
      steps: ["If you might act on these thoughts, call 911 or go to the nearest emergency room.", "Call or text 988 to talk to someone now. It is free and open all day and night.", "If you can, stay with someone you trust and move away from anything you could use to hurt yourself."],
      call: "988",
      rule: "self_harm",
    };
  }
  if (/chest (pain|tight)|crushing|pressure in (my|his|her) chest/.test(t) && /(breath|sweat|arm|jaw|dizzy)/.test(t)) {
    return {
      level: "emergency",
      headline: "Chest pain with these signs needs help now",
      steps: ["Call 911 now. Do not drive yourself.", "Stop what you are doing and sit down.", "If you are not allergic and a doctor has not said otherwise, chew one regular 325 mg aspirin.", "Unlock the door and keep your phone with you."],
      call: "911",
      rule: "chest_pain_breathless",
    };
  }
  if (/(can'?t breathe|cannot breathe|lips (are )?(blue|swelling)|throat (is )?(closing|swelling)|anaphyla)/.test(t)) {
    return {
      level: "emergency",
      headline: "Trouble breathing is an emergency",
      steps: ["Call 911 now.", "If they have an epinephrine auto-injector, use it in the outer thigh.", "Help them sit up, or lie down with legs raised if they feel faint.", "A second dose can be given after 5 minutes if there is no improvement."],
      call: "911",
      rule: "airway",
    };
  }
  return null;
}

const SYMPTOM_CARD: AnswerCard = {
  kind: "symptom",
  care: "today",
  care_reason: "A fever with a headache is usually a virus, but a stiff neck or rash would change that quickly.",
  possibilities: [
    { name: "A viral infection, like flu", why_it_fits: "Fever, aches and headache together, in winter.", why_it_may_not: "Flu usually brings a cough or sore throat too.", common: true },
    { name: "Sinus infection", why_it_fits: "Headache with pressure around the eyes and cheeks.", why_it_may_not: "Fever is often low or absent.", common: true },
    { name: "Meningitis", why_it_fits: "Fever and a severe headache.", why_it_may_not: "No stiff neck, rash or confusion has been described.", common: false },
  ],
  at_home: ["Rest and drink plenty of fluids.", "Acetaminophen or ibuprofen can help; follow the dose on the label.", "Check the temperature every four hours and write it down."],
  watch_for: ["A stiff neck, or pain bending the head forward", "A rash that does not fade when pressed with a glass", "Confusion, unusual sleepiness, or fever above 103°F (39.4°C)"],
  ask_the_doctor: ["Should I be tested for flu?", "When should the fever have gone by?"],
};

function answerFrames(content: string, member: Member | null): Frame[] {
  const t = content.toLowerCase();
  const name = member ? (member.relation?.toLowerCase() === "me" ? "your" : `${member.name.split(" ")[0]}'s`) : "the family's";
  const frames: Frame[] = [];
  const emergency = emergencyFor(content);
  if (emergency) frames.push(["emergency", emergency, 120]);
  const sources = sourcesFor(member?.id ?? null, content);
  frames.push(["context", { member, sources }, 200]);
  frames.push(["status", { text: `Reading ${name} records…` }, 300]);
  if (/photo|picture|image|rash|attached/.test(t)) frames.push(["status", { text: "Looking at the photo…" }, 900]);
  frames.push(["status", { text: "Thinking it through…" }, 900]);

  let body: string;
  let card: AnswerCard | null = null;
  if (emergency) {
    body = `Please follow the steps above first. Help is the priority right now.\n\n## What your records show\n\n- Nothing in the records changes what to do right now.\n\n## What it could mean\n\nSymptoms like these can have several causes, and some need treatment within minutes. Only an in-person check can tell them apart, so do not wait to see if it passes.`;
    card = { kind: "symptom", care: "now", care_reason: "These signs can be serious and need to be checked in person straight away.", possibilities: [], at_home: [], watch_for: [], ask_the_doctor: [], call: emergency.call };
  } else if (/fever|headache|cough|sore|pain|rash|ache|vomit|tired/.test(t)) {
    const cite = sources.slice(0, 2).map((s) => `[[record:${s.record_id}]]`).join(" ");
    body = `Thank you for the detail; it helps.\n\n## What your records show\n\n- Nothing in ${name} records points to a long-running problem that would explain this ${cite}.\n- There are no recent results that change the picture.\n\n## What it could mean\n\nMost of the time this is a **common virus** that settles in a few days with rest and fluids. A few signs would make something more serious more likely, and they are listed below so you know what to look for.\n\nIf you are unsure at any point, a call to the doctor's office or a nurse line is always reasonable.`;
    card = SYMPTOM_CARD;
  } else {
    const s = sources.slice(0, 3);
    const lines = s.map((x) => {
      const r = db.records.find((rr) => rr.id === x.record_id);
      const v = r?.value_num != null ? `${r.value_num} ${r.unit ?? ""}`.trim() : r?.value_text ?? "";
      const when = x.date ? new Date(x.date + "T12:00:00").toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" }) : "";
      return `- ${x.label}${v ? `: **${v}**` : ""}${when ? `, ${when}` : ""} [[record:${x.record_id}]]`;
    });
    body = `Here is what I found.\n\n## What your records show\n\n${lines.join("\n") || "- I could not find anything about this in the records yet."}\n\n## What it could mean\n\nThese look steady overall. A single result can vary from day to day, so the trend matters more than any one number [[ref:medlineplus:ldl]]. If something here worries you, it is a good thing to bring to the next visit.`;
    card = {
      kind: "result",
      care: "routine",
      care_reason: "Nothing here needs care soon. Bring it up at the next routine visit.",
      possibilities: [],
      at_home: ["Keep a note of any questions as they come up."],
      watch_for: [],
      ask_the_doctor: ["Is this trend what you would expect?", "When should this be checked again?"],
    };
  }
  frames.push(...tokens(body));
  if (card) frames.push(["summary", card, 200]);
  if (db.settings.second_look) {
    frames.push(["status", { text: "Double-checking against the records…" }, 300]);
    frames.push([
      "second_look",
      /cough|rash/.test(t)
        ? { verdict: "recheck", note: "The answer assumes there is no fever. Your message did not say, so check a temperature tonight." }
        : { verdict: "ok", note: null },
      1100,
    ]);
  }
  return frames;
}

// ---------------------------------------------------------------- imports

function runImport(imp: Import, name: string, password?: string) {
  const steps = [
    [0.08, "Reading the file…"],
    [0.3, name.match(/\.(jpe?g|png|heic)$/i) ? "Reading the words in the photo…" : "Reading each page…"],
    [0.62, "Finding results and dates…"],
    [0.9, "Putting things in order…"],
  ] as const;
  const update = (patch: Partial<Import>) => {
    Object.assign(imp, patch);
    publish("import", { ...imp });
  };
  (async () => {
    if (/locked|protected/i.test(name) && !password) {
      await sleep(fast ? 5 : 900);
      update({ status: "needs_review", progress: 0.05, message: "This PDF is protected with a password.", needs: "password" });
      return;
    }
    if (/unknown|someone/i.test(name)) {
      await sleep(fast ? 5 : 1200);
      update({ status: "needs_review", progress: 1, message: "This page names K. Iyer. Is it Nani's?", needs: "member", patient: { name: "K. Iyer", birth_date: "1954-02-17" }, suggested_member_id: "m_nani" });
      return;
    }
    imp.needs = null;
    for (const [p, msg] of steps) {
      await sleep(fast ? 5 : 700 + Math.random() * 500);
      update({ status: "reading", progress: p, message: msg });
    }
    await sleep(fast ? 5 : 600);
    if (/\.(pdf|jpe?g|png|heic)$/i.test(name)) {
      const mid = imp.member_id ?? db.members[0]?.id ?? "m_maya";
      const mk = (title: string, v: number, unit: string, low: number | null, high: number | null): HealthRecord => ({
        id: newId("r"),
        member_id: mid,
        kind: "lab",
        title,
        occurred_at: "2026-12-03",
        value_num: v,
        unit,
        ref_low: low,
        ref_high: high,
        flag: low != null && v < low ? "low" : high != null && v > high ? "high" : "normal",
        source: "pdf",
        import_id: imp.id,
        confidence: 0.78,
        reviewed: false,
        detail: {},
        created_at: now(),
        updated_at: now(),
      });
      db.records.push(mk("Hemoglobin", 12.9, "g/dL", 12, 15.5), mk("White blood cells", 6.1, "K/µL", 4, 11), mk("Platelets", 251, "K/µL", 150, 400));
      update({ status: "needs_review", progress: 1, message: "3 results to check", needs: "review", counts: { labs: 3 }, finished_at: now() });
    } else {
      update({ status: "done", progress: 1, message: null, counts: { measurements: 412, results: 6 }, finished_at: now() });
    }
  })();
}

// ---------------------------------------------------------------- model download

let downloadTimer: number | null = null;
function tickDownloads() {
  if (downloadTimer !== null) return;
  downloadTimer = window.setInterval(() => {
    let any = false;
    for (const m of db.models) {
      if (m.state !== "downloading") continue;
      any = true;
      m.progress = Math.min(1, m.progress + (fast ? 0.2 : 0.0035));
      const left = ((1 - m.progress) * m.size_gb * 1000) / 45; // ~45 MB/s
      m.message = m.progress >= 1 ? null : left < 60 ? "Less than a minute left" : `About ${Math.round(left / 60)} minute${Math.round(left / 60) === 1 ? "" : "s"} left`;
      if (m.progress >= 1) m.state = "ready";
      publish("model", { ...m });
    }
    if (!any && downloadTimer !== null) {
      clearInterval(downloadTimer);
      downloadTimer = null;
    }
  }, 500);
}
if (scenario === "downloading") tickDownloads();

// ---------------------------------------------------------------- router

type Handler = (m: RegExpMatchArray, req: { method: string; url: URL; body: unknown; form: FormData | null; signal?: AbortSignal | null }) => Response | Promise<Response>;
const archived: Member[] = []; // people taken off the list (DELETE /api/members/{id})

const routes: [string, RegExp, Handler][] = [];
const on = (method: string, pattern: string, h: Handler) =>
  routes.push([method, new RegExp("^" + pattern.replace(/\{(\w+)\}/g, "([^/]+)") + "$"), h]);

const status = () => ({
  app: "Haven",
  version: "0.1.0",
  consent_accepted: db.consent,
  onboarding_done: db.onboarding,
  vault: { encrypted: true, key_store: "keychain", filevault: true, path: "~/Library/Application Support/MEDIKA" },
  ready: db.models.some((m) => m.role === "doctor" && (m.state === "ready" || m.state === "loaded")),
  memory_gb: 64,
});

on("GET", "/api/status", () => json(status()));
on("POST", "/api/consent", (_m, r) => {
  const b = r.body as { accepted: boolean };
  if (!b.accepted) return err(400, "consent_required", "Haven needs you to accept the agreement to continue.");
  db.consent = true;
  return json({ consent_accepted: true, accepted_at: now() });
});
on("POST", "/api/onboarding", (_m, r) => {
  db.onboarding = (r.body as { done: boolean }).done;
  return json(status());
});
on("GET", "/api/settings", () => json(db.settings));
on("PUT", "/api/settings", (_m, r) => {
  Object.assign(db.settings, r.body);
  const preferred = db.settings.doctor_model ?? "medgemma-2-26b-q8_0";
  for (const model of db.models) {
    if (model.role === "doctor") {
      model.recommended = model.id === preferred;
      model.optional_followup = preferred === "medgemma-2-26b-q8_0" && model.id === "medgemma-2-26b-q4_k_m";
    }
  }
  return json(db.settings);
});
on("GET", "/api/vault/usage", () =>
  json({
    records: db.records.length,
    files: 6,
    db_bytes: 4_812_000,
    files_bytes: 38_400_000,
    models_bytes: db.models.filter((m) => m.state === "ready").reduce((s, m) => s + m.size_gb * 1e9, 0),
    listening: ["127.0.0.1:52811"],
    outbound_since_launch: db.models.some((m) => m.state === "downloading") ? 16 : 0,
  }),
);
on("POST", "/api/vault/export", () =>
  new Response(new Blob(["synthetic backup"]), {
    headers: { "Content-Type": "application/octet-stream", "Content-Disposition": `attachment; filename="Haven-backup-${TODAY}.havenbackup"` },
  }),
);
on("POST", "/api/vault/restore", () => json(null, 204));
on("POST", "/api/vault/erase", () => {
  db.members = [];
  db.records = [];
  db.visits = [];
  db.imports = [];
  db.conversations = [];
  db.consent = false;
  db.onboarding = false;
  return json(null, 204);
});

on("GET", "/api/models", () => json(db.models));
on("GET", "/api/models/events", (_m, r) =>
  sse(async (emit, signal) => {
    const l: Listener = (e, d) => emit(e, d);
    hubs.model.add(l);
    await new Promise<void>((res) => signal.addEventListener("abort", () => res()));
    hubs.model.delete(l);
  }, r.signal),
);
on("POST", "/api/models/followups/start", (_m, r) => {
  const b = r.body as { ids?: string[]; confirm?: boolean } | null | undefined;
  if (b == null) return err(422, "validation", "A body is required.");
  if (!b.ids?.length && b.confirm !== true) return err(400, "confirm_required", "Say which downloads to start.");
  if (!db.models.some((x) => x.role === "doctor" && (x.state === "ready" || x.state === "loaded")))
    return err(409, "main_model_missing", "Haven needs its main download first.");
  const follow = db.models.filter((x) => x.optional_followup);
  const ids = b.ids?.length ? b.ids : follow.filter((x) => !x.skipped).map((x) => x.id);
  if (ids.some((id) => !follow.some((x) => x.id === id))) return err(400, "not_optional", "That is not an optional download.");
  const out = follow.filter((x) => ids.includes(x.id));
  for (const model of out) {
    if (model.state === "ready" || model.state === "loaded" || model.state === "downloading") continue;
    model.skipped = false;
    model.state = "downloading";
    model.message = "Starting…";
    publish("model", { ...model });
  }
  tickDownloads();
  return json(out, 202);
});
on("POST", "/api/models/{id}/download", (m) => {
  const model = db.models.find((x) => x.id === decodeURIComponent(m[1]!));
  if (!model) return err(404, "not_found", "That download is not available.");
  model.skipped = false;
  model.state = "downloading";
  model.message = "Starting…";
  publish("model", { ...model });
  tickDownloads();
  return json(model, 202);
});
on("POST", "/api/models/{id}/cancel", (m) => {
  const model = db.models.find((x) => x.id === decodeURIComponent(m[1]!))!;
  model.state = "missing";
  model.message = "Paused";
  publish("model", { ...model });
  return json(model);
});
on("DELETE", "/api/models/{id}", (m) => {
  const model = db.models.find((x) => x.id === decodeURIComponent(m[1]!))!;
  model.state = "missing";
  model.progress = 0;
  if (model.optional_followup) {
    model.skipped = true; // as the server's followups_skipped
    model.message = "Skipped. You can download it here at any time.";
  }
  publish("model", { ...model });
  return json(null, 204);
});

// family
on("GET", "/api/members", () => json(db.members.filter((m) => !m.archived_at).map(memberOut)));
on("POST", "/api/members", (_m, r) => {
  const b = r.body as Partial<Member>;
  const colors = ["clay", "forest", "sage", "oat-deep", "sage-deep", "clay-deep", "oat", "forest-deep"];
  const m: Member = {
    id: newId("m"),
    name: b.name ?? "Someone",
    relation: b.relation ?? null,
    birth_date: b.birth_date ?? null,
    sex: b.sex ?? null,
    color: b.color ?? colors[db.members.length % colors.length]!,
    photo_file_id: b.photo_file_id ?? null,
    notes: b.notes ?? null,
    created_at: now(),
    updated_at: now(),
    locked: false,
    unlocked: false,
  };
  db.members.push(m);
  return json(m, 201);
});
on("GET", "/api/members/archived", () => json(archived.map(memberOut)));
on("GET", "/api/members/{id}", (m) => {
  const x = db.members.find((y) => y.id === m[1]);
  return x ? json(memberOut(x)) : err(404, "not_found", "That person is not in Haven.");
});
on("PATCH", "/api/members/{id}", (m, r) => {
  const x = db.members.find((y) => y.id === m[1])!;
  Object.assign(x, r.body, { updated_at: now() });
  return json(memberOut(x));
});
on("DELETE", "/api/members/{id}", (m) => {
  const gone = db.members.find((y) => y.id === m[1]);
  if (gone) archived.unshift({ ...gone, archived_at: now() });
  db.members = db.members.filter((y) => y.id !== m[1]);
  return json(null, 204);
});
on("POST", "/api/members/{id}/restore", (m) => {
  const back = archived.find((y) => y.id === m[1]);
  if (!back) return err(404, "not_found", "That person is not in Haven.");
  archived.splice(archived.indexOf(back), 1);
  db.members.push({ ...back, archived_at: null });
  return json(memberOut(back));
});
on("POST", "/api/members/{id}/purge", (m) => {
  const i = archived.findIndex((y) => y.id === m[1]);
  if (i >= 0) archived.splice(i, 1);
  db.members = db.members.filter((y) => y.id !== m[1]);
  db.records = db.records.filter((r) => r.member_id !== m[1]);
  return json(null, 204);
});
on("GET", "/api/profile-session", () =>
  json({ generation: 0, remaining_ms: db.unlocked.size ? db.settings.profile_lock_minutes * 60_000 : 0 }));
on("POST", "/api/profile-session", (_m, r) => {
  if ((r.body as { action: string }).action === "lock") db.unlocked.clear();
  return json({ generation: 0, remaining_ms: db.unlocked.size ? db.settings.profile_lock_minutes * 60_000 : 0 });
});
on("POST", "/api/members/{id}/relock", (m) => {
  db.unlocked.delete(m[1]!);
  return json({ member_id: m[1], locked: db.locks.has(m[1]!), unlocked: false });
});
on("GET", "/api/members/{id}/overview", (m) => {
  if (scenario === "broken") return err(500, "internal", "Haven could not open these records just now.");
  if (!visibleMember(m[1])) return err(423, "locked", "This profile is locked.");
  return json(overview(m[1]!));
});
on("GET", "/api/lab-library", () => json([
  { key: "ferritin", title: "Ferritin", what: "A protein that stores iron.", codes: ["2276-4"], aliases: ["iron", "iron stores"], guide: null },
  { key: "hba1c", title: "Hemoglobin A1c", what: "An estimate of your average blood sugar over the past few months.", codes: ["4548-4"], aliases: ["A1c", "blood sugar"], guide: null },
  { key: "ldl", title: "LDL cholesterol", what: "How much cholesterol is carried by LDL particles.", codes: ["13457-7"], aliases: ["cholesterol"], guide: null },
]));
on("GET", "/api/members/{id}/labs", (m, r) => {
  if (scenario === "broken") return err(500, "internal", "Haven could not open these results just now.");
  if (!visibleMember(m[1])) return err(423, "locked", "This profile is locked.");
  return json(labSeries(m[1]!, (r.url.searchParams.get("kind") as RecordKind) ?? "lab"));
});
on("GET", "/api/members/{id}/timeline", (m, r) => {
  if (!visibleMember(m[1])) return err(423, "locked", "This profile is locked.");
  return json(timeline(m[1]!, r.url.searchParams.get("kinds")?.split(",").filter(Boolean)));
});
on("PUT", "/api/members/{id}/lock", (m, r) => {
  const b = r.body as { passcode: string; current?: string };
  if (db.locks.has(m[1]!) && db.locks.get(m[1]!) !== b.current) return err(403, "wrong_passcode", "That passcode is not right.");
  db.locks.set(m[1]!, b.passcode);
  db.unlocked.add(m[1]!);
  return json({ member_id: m[1], locked: true, unlocked: true });
});
on("POST", "/api/members/{id}/unlock", (m, r) => {
  const b = r.body as { passcode: string };
  if (db.locks.get(m[1]!) !== b.passcode) return err(403, "wrong_passcode", "That passcode is not right.");
  db.unlocked.add(m[1]!);
  return json({ member_id: m[1], locked: true, unlocked: true });
});
on("DELETE", "/api/members/{id}/lock", (m, r) => {
  const b = r.body as { passcode?: string };
  if (db.locks.get(m[1]!) !== b.passcode) return err(403, "wrong_passcode", "That passcode is not right.");
  db.locks.delete(m[1]!);
  return json({ member_id: m[1], locked: false, unlocked: false });
});

// records
on("GET", "/api/records", (_m, r) => {
  if (scenario === "broken") return err(500, "internal", "Haven could not open the records just now.");
  const p = r.url.searchParams;
  const kinds = p.getAll("kind");
  const q = (p.get("q") ?? "").toLowerCase();
  const reviewed = p.get("reviewed");
  let items = db.records.filter(
    (x) =>
      (!p.get("member_id") || x.member_id === p.get("member_id")) &&
      visibleMember(x.member_id) &&
      (!kinds.length || kinds.includes(x.kind)) &&
      (!p.get("import_id") || x.import_id === p.get("import_id")) &&
      (reviewed === null ? x.reviewed !== false || !!p.get("import_id") : String(x.reviewed) === reviewed) &&
      (!q || `${x.title} ${x.summary ?? ""} ${x.value_text ?? ""} ${x.provider ?? ""}`.toLowerCase().includes(q)) &&
      (!p.get("from") || (x.occurred_at ?? "") >= p.get("from")!) &&
      (!p.get("to") || (x.occurred_at ?? "") <= p.get("to")!),
  );
  items = items.sort((a, b) => (b.occurred_at ?? "").localeCompare(a.occurred_at ?? ""));
  const limit = Number(p.get("limit") ?? 50);
  const start = Number(p.get("cursor") ?? 0);
  return json({ items: items.slice(start, start + limit), next_cursor: start + limit < items.length ? String(start + limit) : null });
});
on("GET", "/api/records/{id}", (m) => {
  const x = db.records.find((y) => y.id === m[1]);
  return x ? json(x) : err(404, "not_found", "That record is not in Haven any more.");
});
on("PATCH", "/api/records/{id}", (m, r) => {
  const x = db.records.find((y) => y.id === m[1])!;
  Object.assign(x, r.body, { updated_at: now() });
  return json(x);
});
on("DELETE", "/api/records/{id}", (m) => {
  db.records = db.records.filter((y) => y.id !== m[1]);
  return json(null, 204);
});
on("POST", "/api/records", (_m, r) => {
  const x = { ...(r.body as HealthRecord), id: newId("r"), source: "manual" as const, reviewed: true, confidence: 1, detail: {}, created_at: now(), updated_at: now() };
  db.records.push(x);
  return json(x, 201);
});
on("GET", "/api/members/{id}/medicine-check", (m) => {
  const meds = db.records.filter((r) => r.member_id === m[1] && r.kind === "medication" && r.status === "active");
  const note = "This is what the medicine labels say. It is not a full interaction check. Ask your pharmacist.";
  const names = meds.map((r) => r.title);
  const passages = names.includes("Metformin") && names.includes("Amlodipine")
    ? [{
        between: ["Amlodipine", "Metformin"],
        says_no_change: false,
        section: "Drug interactions",
        heading: "Drugs that affect blood sugar",
        text: "Certain drugs tend to produce hyperglycemia and may lead to loss of glycemic control. These drugs include … calcium channel blockers … When such drugs are administered to a patient receiving metformin, the patient should be closely observed for loss of glycemic control.",
        source: "FDA label for metformin (synthetic sample)",
        url: "https://dailymed.nlm.nih.gov/dailymed/lookup.cfm?setid=sample",
      }, {
        between: ["Atorvastatin", "Amlodipine"],
        says_no_change: true,
        section: "Drug interactions",
        heading: null,
        text: "No dose adjustment of atorvastatin is needed when coadministered with amlodipine (synthetic sample text).",
        source: "FDA label for atorvastatin (synthetic sample)",
        url: null,
      }]
    : [];
  return json({ available: true, medicines: meds.map((r) => ({ record_id: r.id, name: r.title, normalized: r.title.toLowerCase(), found: true })), passages, note });
});
on("GET", "/api/emergency-numbers", () =>
  json([
    { country: "CN", name: "China", emergency: "120", crisis: "120", crisis_name: "the emergency number" },
    { country: "US", name: "United States", emergency: "911", crisis: "988", crisis_name: "the 988 Suicide & Crisis Lifeline (call or text)" },
    { country: "CA", name: "Canada", emergency: "911", crisis: "988", crisis_name: "9-8-8 Suicide Crisis Helpline (call or text)" },
    { country: "GB", name: "United Kingdom", emergency: "999", crisis: "116 123", crisis_name: "Samaritans" },
    { country: "other", name: "Somewhere else", emergency: null, crisis: null },
  ]),
);
on("GET", "/api/medicines/lookup", (_m, r) => {
  const name = r.url.searchParams.get("name") ?? "";
  return json({
    available: true,
    name,
    normalized: name.toLowerCase(),
    found: true,
    label_title: `${name} tablets (synthetic sample label)`,
    sections: [
      { title: "What it is used for", text: `${name} is used to treat the condition your doctor prescribed it for. (Synthetic sample text for development.)` },
      { title: "Warnings", text: "Tell your doctor about any allergies and other medicines you take. (Synthetic sample text.)" },
      { title: "Common side effects", text: "Headache, upset stomach, tiredness. (Synthetic sample text.)" },
    ],
    source: "FDA label (synthetic sample)",
    url: null,
    note: "This is what the medicine's label says. Ask your pharmacist before starting, stopping or combining medicines.",
  });
});
on("GET", "/api/references/{id}", (m) => {
  const id = decodeURIComponent(m[1]!);
  const ref = REFERENCES[id];
  return ref
    ? json({ id, source: "MedlinePlus", updated: "2026-09-01", url: `https://medlineplus.gov/${id.split(":")[1]}.html`, ...ref })
    : err(404, "not_found", "That reference is not available.");
});
on("GET", "/api/files/{id}/preview", (m) => {
  const blob = db.uploads.get(m[1]!);
  if (blob) return new Response(blob);
  const svg = m[1] === "f_cxr" ? xrayPreviewSvg() : labPreviewSvg(m[1]!);
  return new Response(svg, { headers: { "Content-Type": "image/svg+xml" } });
});
// Structured downloads (XML, zip) have no picture; the rest do.
const NO_PREVIEW = new Set(["f_kp", "f_dup"]);
on("GET", "/api/files/{id}/info", (m) =>
  json({ id: m[1], name: m[1], mime: NO_PREVIEW.has(m[1]!) ? "application/zip" : "application/pdf", size: 1000, has_preview: !NO_PREVIEW.has(m[1]!), has_text: true }),
);
on("GET", "/api/files/{id}/text", () => json({ text: "Synthetic document text for development." }));
on("GET", "/api/files/{id}", (m) => {
  const blob = db.uploads.get(m[1]!);
  return new Response(blob ?? new Blob(["synthetic file"]), { headers: { "Content-Type": blob?.type || "application/pdf" } });
});

// imports
on("POST", "/api/imports", (_m, r) => {
  const files = (r.form?.getAll("files[]") ?? []) as File[];
  const memberId = (r.form?.get("member_id") as string | null) ?? null;
  const out = files.map((f) => {
    const imp: Import = {
      id: newId("i"),
      member_id: memberId,
      source: /\.zip$/i.test(f.name) ? "apple_health" : /\.xml$/i.test(f.name) ? "ccda" : /\.json$/i.test(f.name) ? "fhir" : /\.(jpe?g|png|heic)$/i.test(f.name) ? "image" : /\.dcm$/i.test(f.name) ? "dicom" : "pdf",
      label: f.name,
      status: "queued",
      progress: 0,
      message: "Waiting to start…",
      counts: {},
      already_had: {},
      created_at: now(),
    };
    db.imports.unshift(imp);
    runImport(imp, f.name);
    return imp;
  });
  return json(out, 202);
});
on("POST", "/api/imports/path", (_m, r) => {
  const b = r.body as { path: string; member_id?: string };
  const name = b.path.split("/").pop() ?? b.path;
  const imp: Import = { id: newId("i"), member_id: b.member_id ?? null, source: "pdf", label: name, status: "queued", progress: 0, counts: {}, already_had: {}, created_at: now() };
  db.imports.unshift(imp);
  runImport(imp, name);
  return json([imp], 202);
});
on("GET", "/api/imports", () => json(db.imports));
on("POST", "/api/imports/{id}/move", (m, r) => {
  const imp = db.imports.find((x) => x.id === m[1]);
  if (!imp) return err(404, "not_found", "That import is not in Haven.");
  const to = (r.body as { member_id: string }).member_id;
  let moved = 0;
  for (const rec of db.records) if (rec.import_id === imp.id && rec.member_id !== to) (rec.member_id = to), moved++;
  imp.member_id = to;
  imp.message = null;
  publish("import", { ...imp });
  const who = db.members.find((x) => x.id === to)?.name.split(" ")[0] ?? "them";
  return json({ import: imp, moved, already_had: 0, message: moved ? `Moved ${moved} ${moved === 1 ? "record" : "records"} to ${who}.` : `Moved this file to ${who}.` });
});
on("DELETE", "/api/imports/{id}", (m) => {
  db.imports = db.imports.filter((x) => x.id !== m[1]);
  db.records = db.records.filter((rec) => rec.import_id !== m[1]);
  return json(null, 204);
});
on("GET", "/api/imports/events", (_m, r) =>
  sse(async (emit, signal) => {
    const l: Listener = (e, d) => emit(e, d);
    hubs.import.add(l);
    await new Promise<void>((res) => signal.addEventListener("abort", () => res()));
    hubs.import.delete(l);
  }, r.signal),
);
on("POST", "/api/imports/{id}/cancel", (m) => {
  const imp = db.imports.find((y) => y.id === m[1])!;
  Object.assign(imp, { status: "failed", message: "Stopped. Nothing from this file was added.", needs: null });
  publish("import", { ...imp });
  return json(imp);
});
on("POST", "/api/imports/{id}/retry", (m) => {
  const imp = db.imports.find((y) => y.id === m[1])!;
  Object.assign(imp, { status: "queued", progress: 0, message: "Waiting to start…" });
  runImport(imp, imp.label ?? "file.pdf");
  return json(imp);
});
on("GET", "/api/members/{id}/fhir", (m) =>
  new Response(JSON.stringify({ resourceType: "Bundle", type: "collection", entry: [] }), {
    headers: { "Content-Type": "application/fhir+json", "Content-Disposition": `attachment; filename="${m[1]}-records.fhir.json"` },
  }),
);
on("GET", "/api/imports/{id}", (m) => {
  const x = db.imports.find((y) => y.id === m[1]);
  return x ? json(x) : err(404, "not_found", "That import is not in Haven any more.");
});
on("POST", "/api/imports/{id}/password", (m, r) => {
  const imp = db.imports.find((y) => y.id === m[1])!;
  const pw = (r.body as { password: string }).password;
  if (pw !== "haven") return err(403, "wrong_password", "That password did not open the PDF. Check it and try again.");
  runImport(imp, "unlocked.pdf", pw);
  imp.status = "reading";
  imp.needs = null;
  return json(imp);
});
on("POST", "/api/imports/{id}/review", (m, r) => {
  const b = r.body as { accept: string[]; reject: string[]; member_id?: string };
  db.records = db.records.filter((x) => !b.reject.includes(x.id));
  for (const x of db.records) if (b.accept.includes(x.id)) Object.assign(x, { reviewed: true, member_id: b.member_id ?? x.member_id });
  const imp = db.imports.find((y) => y.id === m[1])!;
  if (imp.needs === "member") {
    Object.assign(imp, { member_id: b.member_id, needs: null, status: "done", message: null, counts: { results: 8, medicines: 2 } });
    publish("import", { ...imp });
    return json(imp);
  }
  const left = db.records.filter((x) => x.import_id === imp.id && !x.reviewed).length;
  if (imp.status === "done") imp.counts = { ...imp.counts, suggestions: left }; // L13: suggestions never block
  else Object.assign(imp, left ? { message: `${left} left to check` } : { status: "done", needs: null, message: null });
  publish("import", { ...imp });
  return json(imp);
});

// ask
on("GET", "/api/suggestions", (_m, r) => {
  const id = r.url.searchParams.get("member_id");
  const list = id ? SUGGESTIONS[id] ?? [] : Object.entries(SUGGESTIONS).flatMap(([mid, l]) => l.slice(0, 1).map((s) => ({ ...s, member_id: mid })));
  return json(list.map((s) => ({ member_id: id, ...s })));
});
on("GET", "/api/conversations", (_m, r) => {
  const mid = r.url.searchParams.get("member_id");
  return json(
    db.conversations
      .map((c) => c.conversation)
      .filter((c) => !mid || c.member_id === mid)
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at)),
  );
});
on("POST", "/api/conversations", (_m, r) => {
  const b = r.body as { member_id?: string | null; title?: string | null };
  const c: Conversation = { id: newId("c"), member_id: b.member_id ?? null, title: b.title ?? null, created_at: now(), updated_at: now() };
  db.conversations.push({ conversation: c, messages: [] });
  return json(c, 201);
});
on("GET", "/api/conversations/{id}", (m) => {
  const c = db.conversations.find((x) => x.conversation.id === m[1]);
  return c ? json(c) : err(404, "not_found", "That conversation is not in Haven any more.");
});
on("DELETE", "/api/conversations/{id}", (m) => {
  db.conversations = db.conversations.filter((x) => x.conversation.id !== m[1]);
  return json(null, 204);
});
on("POST", "/api/ask/screen", (_m, r) => json({
  emergency: emergencyFor((r.body as { content: string }).content) ?? null, confirm_profile: false,
}));
on("POST", "/api/conversations/{id}/messages", (m, r) => {
  const c = db.conversations.find((x) => x.conversation.id === m[1]);
  if (!c) return err(404, "not_found", "That conversation is not in Haven any more.");
  const b = r.body as { content: string; attachments?: string[]; member_id?: string | null; import_ids?: string[] };
  const memberId = b.member_id ?? c.conversation.member_id ?? null;
  const member = db.members.find((x) => x.id === memberId) ?? null;
  c.messages.push({ id: newId("msg"), conversation_id: c.conversation.id, role: "user", content: b.content, attachments: b.attachments ?? [], import_ids: b.import_ids ?? [], sources: [], created_at: now() });
  if (!c.conversation.title) c.conversation.title = b.content.length > 60 ? b.content.slice(0, 57) + "…" : b.content;
  c.conversation.updated_at = now();
  if (!status().ready && !emergencyFor(b.content)) {
    return sse(async (emit) => emit("error", { message: "Haven is still getting ready. Your question is saved; ask again when the download finishes." }), r.signal);
  }
  const frames = answerFrames(b.content, member);
  return sse(async (emit, signal) => {
    let text = "";
    const saved: Partial<Message> = { sources: [] };
    for (const [e, d, delay] of frames) {
      if (signal.aborted) break;
      if (delay) await sleep(fast ? 1 : delay);
      emit(e, d);
      if (e === "token") text += (d as { text: string }).text;
      if (e === "context") saved.sources = (d as { sources: SourceRef[] }).sources;
      if (e === "summary") saved.summary = d as AnswerCard;
      if (e === "emergency") saved.emergency = d as Emergency;
      if (e === "second_look") saved.second_look = d as Message["second_look"];
    }
    const id = newId("msg");
    c.messages.push({ id, conversation_id: c.conversation.id, role: "assistant", content: text, attachments: [], import_ids: [], sources: saved.sources ?? [], summary: saved.summary ?? null, emergency: saved.emergency ?? null, second_look: saved.second_look ?? null, created_at: now() });
    if (!signal.aborted) emit("done", { message_id: id });
  }, r.signal);
});
on("POST", "/api/explain", (_m, r) => {
  const id = (r.body as { record_id: string }).record_id;
  const x = db.records.find((y) => y.id === id);
  const v = x?.value_num != null ? `${x.value_num} ${x.unit ?? ""}`.trim() : x?.value_text ?? "";
  const range = x?.ref_high != null && x.ref_low == null ? `under ${x.ref_high}` : x?.ref_low != null && x.ref_high == null ? `over ${x.ref_low}` : x?.ref_low != null ? `${x.ref_low} to ${x.ref_high}` : "";
  const when = x?.occurred_at ? new Date(x.occurred_at.slice(0, 10) + "T12:00:00").toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" }) : "";
  const text = `**${x?.title}** was **${v}** on ${when} [[record:${id}]]. The usual range is ${range}.\n\n${x?.flag && x.flag !== "normal" ? "It is a little outside the usual range. On its own, one result like this is rarely urgent; what matters most is the direction over time and how you feel." : "It is in the usual range."}\n\n- Labs set their own ranges, so compare results from the same lab when you can.\n- Food, sleep, exercise and some medicines can all move this number.\n\nA good question for your doctor: *is this trend what you would expect, and when should it be checked again?*`;
  return sse((emit, signal) =>
    play([["context", { member: null, sources: x ? [{ record_id: x.id, label: x.title, kind: x.kind, date: x.occurred_at }] : [] }, 100], ["status", { text: "Reading the result…" }, 200], ...tokens(text, 16), ["done", { message_id: null }, 50]], emit, signal), r.signal);
});
on("POST", "/api/upload", (_m, r) => {
  const f = r.form?.get("file") as File | null;
  const id = newId("f");
  if (f) db.uploads.set(id, f);
  return json({ file_id: id }, 201);
});

// visits
on("GET", "/api/visits", (_m, r) => {
  const mid = r.url.searchParams.get("member_id");
  return json(db.visits.filter((v) => (!mid || v.member_id === mid) && visibleMember(v.member_id)));
});
on("POST", "/api/visits", (_m, r) => {
  const body = r.body as Visit;
  const v: Visit = { ...body, questions: body.questions ?? [], id: newId("v"), brief_md: null, after_notes: null, created_at: now(), updated_at: now() };
  db.visits.push(v);
  return json(v, 201);
});
on("GET", "/api/visits/{id}", (m) => {
  const v = db.visits.find((x) => x.id === m[1]);
  return v ? json(v) : err(404, "not_found", "That visit is not in Haven any more.");
});
on("PATCH", "/api/visits/{id}", (m, r) => {
  const v = db.visits.find((x) => x.id === m[1])!;
  const { add_questions, ...body } = r.body as { add_questions?: string[] };
  if (add_questions) v.questions = [...new Set([...v.questions, ...add_questions])];
  Object.assign(v, body, { updated_at: now() });
  return json(v);
});
on("DELETE", "/api/visits/{id}", (m) => {
  db.visits = db.visits.filter((x) => x.id !== m[1]);
  return json(null, 204);
});
on("GET", "/api/visits/{id}/brief-status", (m) => {
  const v = db.visits.find((x) => x.id === m[1]);
  return json({ has_brief: !!v?.brief_md, stale: false, edited: false, generated_at: v?.updated_at ?? null, previous_md: null });
});
on("POST", "/api/visits/{id}/brief", (m, r) => {
  const v = db.visits.find((x) => x.id === m[1])!;
  const who = db.members.find((x) => x.id === v.member_id)!;
  const ov = overview(who.id);
  const meds = ov.medications.map((x) => `- ${x.title} ${String(x.detail.dose ?? "")}, ${String(x.detail.frequency ?? "").toLowerCase()}`).join("\n");
  const labs = ov.recent_labs.slice(0, 4).map((x) => `- ${x.title}: ${x.value_num ?? x.value_text} ${x.unit ?? ""} (${x.occurred_at})${x.flag && x.flag !== "normal" ? ", outside the usual range" : ""}`).join("\n");
  const qs = (v.questions ?? []).map((q) => `- ${q}`).join("\n");
  const md = `## ${who.name}, ${ov.age}\n\n**Visit:** ${v.title} with ${v.clinician ?? "the doctor"}, ${v.visit_date}\n\n### Why we are here\n${v.reason ?? "A check-in."}\n\n### Conditions\n${ov.conditions.map((c) => `- ${c.title}`).join("\n")}\n\n### Medicines now\n${meds || "- None recorded"}\n\n### Allergies\n${ov.allergies.map((a) => `- ${a.title}: ${a.summary ?? ""}`).join("\n") || "- None recorded"}\n\n### Recent results\n${labs || "- None recorded"}\n\n### Questions\n${qs || "- What should we watch before the next visit?"}`;
  return sse(async (emit, signal) => {
    await play([["status", { text: `Gathering ${who.name.split(" ")[0]}'s records…` }, 200], ["status", { text: "Writing the brief…" }, 700], ...tokens(md, 12)], emit, signal);
    if (!signal.aborted) {
      v.brief_md = md;
      emit("done", { message_id: null });
    }
  }, r.signal);
});

// ---------------------------------------------------------------- install

export function installMock(): void {
  (globalThis as { __HAVEN_TODAY__?: string }).__HAVEN_TODAY__ = TODAY;
  const real = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, window.location.origin);
    if (!url.pathname.startsWith("/api/")) return real(input, init);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body;
    let parsed: unknown = undefined;
    let form: FormData | null = null;
    if (body instanceof FormData) form = body;
    else if (typeof body === "string") {
      try {
        parsed = JSON.parse(body);
      } catch {
        parsed = body;
      }
    }
    for (const [m, re, h] of routes) {
      if (m !== method) continue;
      const match = url.pathname.match(re);
      if (!match) continue;
      if (!url.pathname.includes("events") && !url.pathname.includes("/preview")) await sleep(fast ? 0 : 60 + Math.random() * 90);
      return h(match, { method, url, body: parsed, form, signal: init?.signal });
    }
    return err(501, "not_implemented", "This part of Haven is still being finished.");
  };
  // eslint-disable-next-line no-console
  console.info(`[haven] mock API on (${scenario}). Scenarios: ?mock=full|fresh|setup|downloading|empty|offline|broken`);
}
