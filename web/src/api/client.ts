// The only way the interface talks to the server. Same origin, token-authenticated.
//
// A production launch redirects to its own directory with an HttpOnly cookie.
// Vite's development proxy supplies the token header at the root instead.

import type {
  AskEvent,
  FileRef,
  FileText,
  ImportMoveResult,
  BriefStatus,
  ConsentResponse,
  Conversation,
  ConversationCreate,
  ConversationDetail,
  Emergency,
  EmergencyNumbers,
  EnteredLab,
  ErrorBody,
  ExplainRequest,
  HealthRecord,
  Import,
  ImportEvent,
  LabEntryRequest,
  LabReport,
  LabReportRequest,
  LabSeries,
  LabTopic,
  LockRemove,
  LockSet,
  LockStatus,
  Member,
  MemberCreate,
  MemberPatch,
  MedicineCheck,
  MedicineLookup,
  MessageCreate,
  ModelEvent,
  ModelStatus,
  Overview,
  RecordCreate,
  RecordKind,
  RecordPage,
  RecordPatch,
  Reference,
  ReviewRequest,
  Settings,
  SettingsPatch,
  Status,
  Suggestion,
  TimelineMonth,
  UploadResult,
  VaultUsage,
  Visit,
  VisitCreate,
  VisitPatch,
} from "./types";

// The URL contains a directory identifier, never the browser credential.
// Scope every API call and media URL to the same launch as the interface.
const root = typeof window === "undefined" ? "" :
  window.location.pathname.match(/^\/_medika\/[a-zA-Z0-9_-]{32}(?=\/)/)?.[0] ?? "";

/** A failed request, with the server's plain-words message (safe to show). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  /** 429 "too_many_tries": seconds until another passcode try is allowed. */
  readonly retryAfter: number | null;
  constructor(status: number, code: string, message: string, retryAfter: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

function headers(extra?: HeadersInit, json = false): Headers {
  const h = new Headers(extra);
  if (json) h.set("Content-Type", "application/json");
  return h;
}

async function toError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as ErrorBody;
    if (body?.error?.message) return new ApiError(res.status, body.error.code, body.error.message, body.error.retry_after_seconds ?? null);
  } catch {
    // not JSON
  }
  return new ApiError(res.status, "http_" + res.status, "MEDIKA 暂时无法执行此操作。");
}

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

/** JSON request. `body` may be a plain object (sent as JSON) or FormData (multipart). */
export async function request<T>(
  method: Method,
  path: string,
  body?: unknown,
  init: {
    signal?: AbortSignal;
    query?: { [key: string]: string | number | boolean | string[] | null | undefined };
    /** Extra request headers (e.g. If-Match). */
    headers?: { [k: string]: string };
    /** Receives the response headers (e.g. ETag). */
    onHeaders?: (h: Headers) => void;
  } = {},
): Promise<T> {
  const isForm = body instanceof FormData;
  const res = await fetch(root + withQuery(path, init.query), {
    method,
    headers: headers(init.headers, body !== undefined && !isForm),
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    credentials: "same-origin",
    signal: init.signal,
  });
  init.onHeaders?.(res.headers);
  if (!res.ok) throw await toError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

function withQuery(
  path: string,
  query?: { [key: string]: string | number | boolean | string[] | null | undefined },
): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null) continue;
    if (Array.isArray(v)) v.forEach((item) => params.append(k, item));
    else params.append(k, String(v));
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

/**
 * Server-sent events over fetch for GET or POST, using the launch cookie.
 * Yields `{event, data}` with `data` parsed from JSON. Ends when the
 * server closes the stream; abort with `signal` to stop (the server then stops generating).
 */
export async function* streamSSE<E extends { event: string; data: unknown }>(
  path: string,
  opts: { method?: "GET" | "POST"; body?: unknown; signal?: AbortSignal } = {},
): AsyncGenerator<E> {
  const res = await fetch(root + path, {
    method: opts.method ?? "GET",
    headers: headers({ Accept: "text/event-stream" }, opts.body !== undefined),
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    credentials: "same-origin",
    signal: opts.signal,
  });
  if (!res.ok) throw await toError(res);
  if (!res.body) return;

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value.replace(/\r\n?/g, "\n");
      let end: number;
      while ((end = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        const parsed = parseFrame(frame);
        if (parsed) yield parsed as E;
      }
    }
  } finally {
    reader.cancel().catch(() => {});
  }
}

export function parseFrame(frame: string): { event: string; data: unknown } | null {
  let event = "message";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (!line || line.startsWith(":")) continue; // comment / keep-alive
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  if (data.length === 0) return null;
  const raw = data.join("\n");
  try {
    return { event, data: JSON.parse(raw) };
  } catch {
    return { event, data: raw };
  }
}

/** Generation has an explicit terminal frame. A closed connection alone
 * cannot turn a partial chat, lab explanation or visit brief into a result. */
async function* answerStream(path: string, opts: { method: "POST"; body?: unknown; signal?: AbortSignal }): AsyncGenerator<AskEvent> {
  let complete = false;
  for await (const event of streamSSE<AskEvent>(path, opts)) {
    if (complete) continue;
    complete = event.event === "done" || event.event === "error";
    yield event;
  }
  if (!complete && !opts.signal?.aborted) {
    yield { event: "error", data: { code: "incomplete", message: "MEDIKA 在完成前被中断，请重试。" } };
  }
}

// ---------------------------------------------------------------- typed endpoints (design §7)

const enc = encodeURIComponent;

export interface RecordFilter {
  member_id?: string | null;
  kind?: RecordKind[];
  q?: string | null;
  from?: string | null;
  to?: string | null;
  limit?: number;
  cursor?: string | null;
  import_id?: string | null;
  reviewed?: boolean | null;
}

/** URL of a stored original or its rendered preview (same origin; the cookie authenticates). */
export const fileUrl = (id: string) => `${root}/api/files/${enc(id)}`;
export const previewUrl = (id: string) => `${root}/api/files/${enc(id)}/preview`;
export const briefHtmlUrl = (visitId: string) => `${root}/api/visits/${enc(visitId)}/brief.html`;

export const api = {
  // app
  status: (signal?: AbortSignal) => request<Status>("GET", "/api/status", undefined, { signal }),
  consent: (accepted: boolean) => request<ConsentResponse>("POST", "/api/consent", { accepted }),
  onboarding: (done: boolean) => request<Status>("POST", "/api/onboarding", { done }),
  settings: () => request<Settings>("GET", "/api/settings"),
  updateSettings: (patch: SettingsPatch) =>
    request<Settings>("PUT", "/api/settings", patch),
  usage: () => request<VaultUsage>("GET", "/api/vault/usage"),
  /** A sealed backup (D52), returned as a Blob with the server's file name; the caller saves it. */
  exportVault: async (passphrase: string): Promise<{ blob: Blob; name: string }> => {
    const res = await fetch(root + "/api/vault/export", {
      method: "POST",
      headers: headers(undefined, true),
      body: JSON.stringify({ passphrase }),
      credentials: "same-origin",
    });
    if (!res.ok) throw await toError(res);
    const cd = res.headers.get("Content-Disposition") ?? "";
    const name = /filename="?([^";]+)"?/.exec(cd)?.[1] ?? "MEDIKA backup.medikabackup";
    return { blob: await res.blob(), name };
  },
  restoreVault: (file: File, passphrase: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("passphrase", passphrase);
    return request<void>("POST", "/api/vault/restore", form);
  },
  eraseVault: (models = false) =>
    request<void>("POST", "/api/vault/erase", { confirm: "erase" }, { query: { models: models || undefined } }),

  // models (Settings → Advanced and the first-run download only)
  models: () => request<ModelStatus[]>("GET", "/api/models"),
  /** Queue the background follow-ups (fallback, document reader). Safe to repeat (D110). */
  /** Optional extras the person chose (L9): only ever from a click. Checks free disk space. */
  startFollowups: (ids: string[]) => request<ModelStatus[]>("POST", "/api/models/followups/start", { ids }),
  downloadModel: (id: string) => request<ModelStatus>("POST", `/api/models/${enc(id)}/download`),
  cancelModel: (id: string) => request<ModelStatus>("POST", `/api/models/${enc(id)}/cancel`),
  deleteModel: (id: string) => request<void>("DELETE", `/api/models/${enc(id)}`),
  modelEvents: (signal?: AbortSignal) => streamSSE<ModelEvent>("/api/models/events", { signal }),

  // family
  members: () => request<Member[]>("GET", "/api/members"),
  archivedMembers: () => request<Member[]>("GET", "/api/members/archived"),
  restoreMember: (id: string) => request<Member>("POST", `/api/members/${enc(id)}/restore`),
  purgeMember: (id: string) => request<void>("POST", `/api/members/${enc(id)}/purge`, { confirm: "delete" }),
  member: (id: string) => request<Member>("GET", `/api/members/${enc(id)}`),
  createMember: (body: MemberCreate) => request<Member>("POST", "/api/members", body),
  updateMember: (id: string, patch: MemberPatch) =>
    request<Member>("PATCH", `/api/members/${enc(id)}`, patch),
  deleteMember: (id: string, purge = false) =>
    request<void>("DELETE", `/api/members/${enc(id)}`, undefined, { query: { purge: purge || undefined } }),
  /** The member's records as a FHIR R4 Bundle, for taking elsewhere. */
  exportFhir: async (id: string): Promise<{ blob: Blob; name: string }> => {
    const res = await fetch(`${root}/api/members/${enc(id)}/fhir`, { headers: headers(), credentials: "same-origin" });
    if (!res.ok) throw await toError(res);
    const cd = res.headers.get("Content-Disposition") ?? "";
    return { blob: await res.blob(), name: /filename="?([^";]+)"?/.exec(cd)?.[1] ?? "records.fhir.json" };
  },
  overview: (id: string, signal?: AbortSignal) =>
    request<Overview>("GET", `/api/members/${enc(id)}/overview`, undefined, { signal }),
  labEntry: (id: string, body: LabEntryRequest, signal?: AbortSignal) =>
    request<EnteredLab[]>("POST", `/api/members/${enc(id)}/lab-entry`, body, { signal }),
  labReport: (id: string, body: LabReportRequest, signal?: AbortSignal) =>
    request<LabReport>("POST", `/api/members/${enc(id)}/lab-report`, body, { signal }),
  labLibrary: (signal?: AbortSignal) => request<LabTopic[]>("GET", "/api/lab-library", undefined, { signal }),
  labs: (id: string, kind: "lab" | "vital" = "lab", signal?: AbortSignal, key?: string) =>
    request<LabSeries[]>("GET", `/api/members/${enc(id)}/labs`, undefined, { signal, query: { kind, key } }),
  reportLabs: (memberId: string, fileId: string, signal?: AbortSignal) =>
    request<LabSeries[]>("GET", `/api/members/${enc(memberId)}/labs`, undefined, { signal, query: { file_id: fileId } }),
  timeline: (id: string, opts: { from?: string; to?: string; kinds?: RecordKind[] } = {}) =>
    request<TimelineMonth[]>("GET", `/api/members/${enc(id)}/timeline`, undefined, {
      query: { from: opts.from, to: opts.to, kinds: opts.kinds?.join(",") || undefined },
    }),
  /** Close an unlocked profile again now ("Lock now"); vault: POST /api/members/{id}/relock. */
  profileSession: (action: "check" | "activity" | "lock") =>
    request<{ generation: number; remaining_ms: number }>(action === "check" ? "GET" : "POST",
      "/api/profile-session", action === "check" ? undefined : { action }, { signal: AbortSignal.timeout(6000) }),
  relock: (id: string) => request<LockStatus>("POST", `/api/members/${enc(id)}/relock`),
  setLock: (id: string, body: LockSet) => request<LockStatus>("PUT", `/api/members/${enc(id)}/lock`, body),
  unlock: (id: string, passcode: string) =>
    request<LockStatus>("POST", `/api/members/${enc(id)}/unlock`, { passcode }),
  removeLock: (id: string, body: LockRemove) =>
    request<LockStatus>("DELETE", `/api/members/${enc(id)}/lock`, body),

  // records
  records: (f: RecordFilter = {}, signal?: AbortSignal) =>
    request<RecordPage>("GET", "/api/records", undefined, {
      signal,
      query: {
        member_id: f.member_id,
        kind: f.kind,
        q: f.q || undefined,
        from: f.from,
        to: f.to,
        limit: f.limit,
        cursor: f.cursor,
        import_id: f.import_id,
        reviewed: f.reviewed ?? undefined,
      },
    }),
  /** 取回符合筛选条件的全部记录：沿 next_cursor 翻页直到结束，避免固定 500 条把更早的记录截掉。 */
  allRecords: async (f: Omit<RecordFilter, "cursor" | "limit"> = {}, signal?: AbortSignal): Promise<HealthRecord[]> => {
    const out: HealthRecord[] = [];
    let cursor: string | undefined;
    for (let i = 0; i < 400; i++) {
      const page = await api.records({ ...f, limit: 500, cursor }, signal);
      out.push(...page.items);
      if (!page.next_cursor || page.next_cursor === cursor) break;
      cursor = page.next_cursor;
    }
    return out;
  },
  record: (id: string, signal?: AbortSignal) =>
    request<HealthRecord>("GET", `/api/records/${enc(id)}`, undefined, { signal }),
  createRecord: (body: RecordCreate) => request<HealthRecord>("POST", "/api/records", body),
  updateRecord: (id: string, patch: RecordPatch) =>
    request<HealthRecord>("PATCH", `/api/records/${enc(id)}`, patch),
  deleteRecord: (id: string) => request<void>("DELETE", `/api/records/${enc(id)}`),
  fileInfo: (id: string, signal?: AbortSignal) => request<FileRef>("GET", `/api/files/${enc(id)}/info`, undefined, { signal }),
  /** The text MEDIKA read from a stored document (vault). */
  filePage: async (id: string, page: number, password: string, line: string, signal?: AbortSignal, lines?: string[]) => {
    const response = await fetch(`${root}/api/files/${enc(id)}/page`, {
      method: "POST", credentials: "same-origin", headers: headers(undefined, true), signal, cache: "no-store",
      body: JSON.stringify({ page, password: password || undefined, line, lines }),
    });
    if (!response.ok) throw await toError(response);
    const count = Number(response.headers.get("X-MEDIKA-Pages"));
    if (!Number.isSafeInteger(count) || count < page || response.headers.get("content-type") !== "image/png") {
      throw new ApiError(0, "page", "MEDIKA 无法显示此页面。");
    }
    const mark = response.headers.get("X-MEDIKA-Mark")?.split(",").map(Number);
    let marks: unknown[] = [];
    const multi = response.headers.get("X-MEDIKA-Marks");
    if (multi && lines?.length) {
      try {
        const boxes: unknown = JSON.parse(multi);
        if (Array.isArray(boxes) && boxes.length === lines.length) marks = boxes;
      } catch { /* Missing highlights should never hide the original. */ }
    }
    return { blob: await response.blob(), count, mark, marks };
  },

  fileText: (id: string, signal?: AbortSignal) => request<FileText>("GET", `/api/files/${enc(id)}/text`, undefined, { signal }),
  emergencyNumbers: () => request<EmergencyNumbers[]>("GET", "/api/emergency-numbers"),
  medicineCheck: (memberId: string, signal?: AbortSignal) =>
    request<MedicineCheck>("GET", `/api/members/${enc(memberId)}/medicine-check`, undefined, { signal }),
  medicineLookup: (name: string, signal?: AbortSignal) =>
    request<MedicineLookup>("GET", "/api/medicines/lookup", undefined, { signal, query: { name } }),
  reference: (id: string, signal?: AbortSignal) =>
    request<Reference>("GET", `/api/references/${enc(id)}`, undefined, { signal }),

  // imports
  importFiles: (files: File[], memberId?: string | null, signal?: AbortSignal) => {
    const form = new FormData();
    files.forEach((f) => form.append("files[]", f, f.name));
    if (memberId) form.append("member_id", memberId);
    return request<Import[]>("POST", "/api/imports", form, { signal });
  },
  importPath: (path: string, memberId?: string | null) =>
    request<Import[]>("POST", "/api/imports/path", { path, member_id: memberId ?? null }),
  imports: (signal?: AbortSignal) => request<Import[]>("GET", "/api/imports", undefined, { signal }),
  import: (id: string, signal?: AbortSignal) => request<Import>("GET", `/api/imports/${enc(id)}`, undefined, { signal }),
  /** The import and its ETag, to send back as If-Match when deciding (stale-page guard). */
  importTagged: async (id: string): Promise<{ imp: Import; etag: string | null }> => {
    let etag: string | null = null;
    const imp = await request<Import>("GET", `/api/imports/${enc(id)}`, undefined, { onHeaders: (h) => (etag = h.get("ETag")) });
    return { imp, etag };
  },
  /** With `etag`, a page that changed since it was shown gets 409 and nothing is applied. */
  review: (id: string, body: ReviewRequest, etag?: string | null) =>
    request<Import>("POST", `/api/imports/${enc(id)}/review`, body, etag ? { headers: { "If-Match": etag } } : {}),
  cancelImport: (id: string) => request<Import>("POST", `/api/imports/${enc(id)}/cancel`),
  retryImport: (id: string) => request<Import>("POST", `/api/imports/${enc(id)}/retry`),
  /** Give every record of an import to someone else (decided or not). */
  /** `message` says what happened; `moved: 0` means nothing changed hands. */
  moveImport: (id: string, memberId: string) =>
    request<ImportMoveResult>("POST", `/api/imports/${enc(id)}/move`, { member_id: memberId }),
  /** Remove an import with the records it made (and its file when nothing else uses it). */
  deleteImport: (id: string) => request<void>("DELETE", `/api/imports/${enc(id)}`),
  importPassword: (id: string, password: string) =>
    request<Import>("POST", `/api/imports/${enc(id)}/password`, { password }),
  importEvents: (signal?: AbortSignal) => streamSSE<ImportEvent>("/api/imports/events", { signal }),

  // ask
  conversations: (memberId?: string | null) =>
    request<Conversation[]>("GET", "/api/conversations", undefined, { query: { member_id: memberId } }),
  createConversation: (body: ConversationCreate) =>
    request<Conversation>("POST", "/api/conversations", body),
  conversation: (id: string, signal?: AbortSignal) =>
    request<ConversationDetail>("GET", `/api/conversations/${enc(id)}`, undefined, { signal }),
  deleteConversation: (id: string) => request<void>("DELETE", `/api/conversations/${enc(id)}`),
  quickLookup: (content: string, signal?: AbortSignal) =>
    request<{ emergency: Emergency | null; topics: {
      title: string; summary: string; source: string; reference_id: string | null;
      sections: Record<string, string>; question: string | null;
    }[] }>("POST", "/api/ask/lookup", { content }, { signal }),

  screenBeforeWait: (body: Pick<MessageCreate, "content" | "member_id" | "keep_member">, signal?: AbortSignal) =>
    request<{ emergency: Emergency | null; confirm_profile: boolean }>("POST", "/api/ask/screen", body, { signal }),
  /** POST /api/conversations/{id}/messages: the answer stream. */
  ask: (conversationId: string, body: MessageCreate, signal?: AbortSignal) =>
    answerStream(`/api/conversations/${enc(conversationId)}/messages`, {
      method: "POST",
      body,
      signal,
    }),
  explain: (body: ExplainRequest, signal?: AbortSignal) =>
    answerStream("/api/explain", { method: "POST", body, signal }),
  upload: (file: File, signal?: AbortSignal) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return request<UploadResult>("POST", "/api/upload", form, { signal });
  },
  suggestions: (memberId?: string | null, signal?: AbortSignal) =>
    request<Suggestion[]>("GET", "/api/suggestions", undefined, { signal, query: { member_id: memberId } }),

  // visits
  visits: (memberId?: string | null) =>
    request<Visit[]>("GET", "/api/visits", undefined, { query: { member_id: memberId } }),
  visit: (id: string) => request<Visit>("GET", `/api/visits/${enc(id)}`),
  createVisit: (body: VisitCreate) => request<Visit>("POST", "/api/visits", body),
  updateVisit: (id: string, patch: VisitPatch) =>
    request<Visit>("PATCH", `/api/visits/${enc(id)}`, patch),
  deleteVisit: (id: string) => request<void>("DELETE", `/api/visits/${enc(id)}`),
  briefStatus: (id: string, signal?: AbortSignal) =>
    request<BriefStatus>("GET", `/api/visits/${enc(id)}/brief-status`, undefined, { signal }),
  brief: (id: string, signal?: AbortSignal) =>
    answerStream(`/api/visits/${enc(id)}/brief`, { method: "POST", signal }),
};
