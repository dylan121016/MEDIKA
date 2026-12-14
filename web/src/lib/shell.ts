// The native shell bridge (design §13 L7). In the Mac app, WKWebView exposes
// window.webkit.messageHandlers.haven; in a browser it is absent and every helper falls back
// to ordinary browser behaviour.

type ShellMessage =
  | { type: "openFiles"; member_id?: string | null }
  | { type: LocalSource; member_id: string }
  | ({ type: "sendVisit" } & VisitSelection)
  | { type: "clearTransfers" | "openSample" | "closeSample" }
  | { type: "print"; url?: string }
  | { type: "authenticate"; reason: string }
  | { type: "resetPasscode"; member_id: string; reason?: string }
  | { type: "takeOpenedFiles" }
  | { type: "revealInFinder"; path: string }
  | { type: "openExternal"; url: string };

interface Handler {
  postMessage(message: ShellMessage): unknown;
}

function handler(): Handler | null {
  const w = window as unknown as { webkit?: { messageHandlers?: { haven?: Handler } } };
  return w.webkit?.messageHandlers?.haven ?? null;
}

export const hasShell = (): boolean => handler() !== null;

function post(message: ShellMessage): Promise<unknown> {
  const h = handler();
  if (!h) return Promise.resolve(undefined);
  try {
    // A reply handler returns a Promise; a plain handler returns undefined. A message the
    // shell does not know rejects; treat that as "not available" rather than an error.
    return Promise.resolve(h.postMessage(message)).catch(() => undefined);
  } catch {
    return Promise.resolve(undefined);
  }
}

/** Native open panel; the shell sends the chosen paths to POST /api/imports/path itself
 * (D57) and progress arrives on the imports stream. Returns null without a shell. */
/** A file the server would not take, with its own plain-words reason. */
export interface RefusedPath {
  path: string;
  message: string;
}

export async function openFilesNative(memberId?: string | null): Promise<{ paths: string[]; imported: number; refused: RefusedPath[] } | null> {
  if (!hasShell()) return null;
  const r = (await post({ type: "openFiles", member_id: memberId ?? null })) as { paths?: string[]; imported?: number; refused?: RefusedPath[] } | undefined;
  return { paths: r?.paths ?? [], imported: r?.imported ?? 0, refused: r?.refused ?? [] };
}

export type LocalSource = "receiveHealth" | "reportFolder";

type VisitSelection = {
  member_id: string;
  record_ids: string[];
  include_name: boolean;
  include_provider: boolean;
  questions: string[];
};

export async function sendVisit(selection: VisitSelection): Promise<{ message?: string; error?: string }> {
  if (!supportsSource("sendVisit")) return { error: "Open the report in the latest Haven Mac app." };
  const result = await post({ type: "sendVisit", ...selection });
  return result && typeof result === "object"
    ? result as { message?: string; error?: string }
    : { error: "Haven couldn’t open the transfer. Please try again." };
}

export function clearTransfers() {
  if (supportsSource("sendVisit")) void post({ type: "clearTransfers" });
}

type Capability = LocalSource | "sendVisit" | "openSample" | "closeSample";

export function openSample() {
  if (supportsSource("openSample")) void post({ type: "openSample" });
}

export function closeSample() {
  if (supportsSource("closeSample")) void post({ type: "closeSample" });
}

/** Browser-only sessions and older Mac builds may lack these capabilities. */
export function supportsSource(source: Capability): boolean {
  const shell = (window as Window & { havenShell?: Partial<Record<Capability, boolean>> }).havenShell;
  return hasShell() && shell?.[source] === true;
}

export async function chooseSource(type: LocalSource, memberId: string): Promise<{ message?: string; error?: string }> {
  if (!supportsSource(type)) return { error: "Open Add a record in the latest Haven Mac app." };
  const reply = await post({ type, member_id: memberId });
  if (reply === null) return {}; // canceled the folder picker
  return reply && typeof reply === "object"
    ? reply as { message?: string; error?: string }
    : { error: "Haven couldn’t open that source. Please try again." };
}

/** Files opened with Haven (Open With, the Dock, folders dropped on the window) waiting for
 * the page to import them. Clears the shell's queue. */
export async function takeOpenedFiles(): Promise<string[]> {
  if (!hasShell()) return [];
  const r = (await post({ type: "takeOpenedFiles" })) as { paths?: string[] } | undefined;
  return r?.paths ?? [];
}

/** Print (or save as PDF). With a URL, the shell prints that page; otherwise this page. */
export function printPage(url?: string): void {
  if (hasShell()) void post({ type: "print", url });
  else window.print();
}

/** Touch ID or the Mac password. Resolves false when there is no shell. */
export async function authenticate(reason: string): Promise<boolean> {
  if (!hasShell()) return false;
  return (await post({ type: "authenticate", reason })) === true;
}

/** Forgotten passcode: the shell asks for Touch ID or the Mac password, then removes the
 * passcode with a one-time nonce it gets from the server (L5). Resolves false without a shell. */
export async function resetPasscode(memberId: string, reason: string): Promise<boolean> {
  if (!hasShell()) return false;
  return (await post({ type: "resetPasscode", member_id: memberId, reason })) === true;
}

export function revealInFinder(path: string): void {
  void post({ type: "revealInFinder", path });
}

/** Open a page in the browser. In the Mac app only allow-listed https pages open; resolves
 * false when the shell refuses. */
export async function openExternal(url: string): Promise<boolean> {
  if (hasShell()) return (await post({ type: "openExternal", url })) === true;
  return window.open(url, "_blank", "noopener,noreferrer") !== null;
}
