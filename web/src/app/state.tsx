// App-wide state: status, settings, the family, who "this is about", the download in
// progress, toasts, and the record side panel. One provider, small hooks.

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import type { HealthRecord, Member, ModelStatus, Settings, Status } from "../api/types";
import { setDisplayUnits } from "../lib/format";

export interface PanelTarget {
  kind: "record" | "ref";
  id: string;
  label?: string;
}

export type QuickAddKind = "medication" | "measurement" | "condition" | "allergy" | "immunization" | "note";

export interface QuickAddTarget {
  kind: QuickAddKind;
  memberId?: string | null;
  /** Edit this record instead of adding one (PATCH /api/records/{id}). */
  record?: HealthRecord;
}

export interface Toast {
  id: number;
  text: string;
  action?: { label: string; run: () => void };
}

interface AppState {
  status: Status;
  refreshStatus: () => Promise<Status>;
  settings: Settings | null;
  saveSettings: (patch: Partial<Settings>) => Promise<void>;
  members: Member[];
  membersLoaded: boolean;
  refreshMembers: () => Promise<Member[]>;
  memberById: (id: string | null | undefined) => Member | undefined;
  /** Who "this is about" across Today, Health, Medicines. */
  focusId: string | null;
  setFocusId: (id: string | null) => void;
  focus: Member | undefined;
  models: ModelStatus[];
  /** The first-run download, summarised: null when nothing is downloading or missing. */
  download: DownloadSummary | null;
  refreshModels: () => Promise<void>;
  /** Shows a toast; returns its id (for dismissToast). */
  toast: (text: string, action?: Toast["action"]) => number;
  toasts: Toast[];
  dismissToast: (id: number) => void;
  panel: PanelTarget | null;
  openPanel: (t: PanelTarget | null) => void;
  /** "Add by hand": which short form is open, and for whom. */
  quickAdd: QuickAddTarget | null;
  openQuickAdd: (t: QuickAddTarget | null) => void;
  /** Bumped after something is added, so the screen showing it reloads. */
  dataVersion: number;
  dataChanged: () => void;
}

export interface DownloadSummary {
  state: "downloading" | "paused" | "missing" | "error" | "done";
  progress: number; // 0..1 over every recommended model
  totalGb: number;
  doneGb: number;
  message: string | null;
  ids: string[];
}

const Ctx = createContext<AppState | null>(null);

/** The one reminder line Haven shows under every screen. */
export function footerLine(emergencyNumber: string | null | undefined): string {
  return `Health information, not a medical diagnosis. In an emergency, call ${emergencyNumber || "your local emergency number"}.`;
}

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp outside AppProvider");
  return v;
}

const FOCUS_KEY = "haven.focus";

/** Models the first run should fetch: the recommended ones, else every main model that is
 * not a choice of quality (the server decides; see types ProposedModelStatus). */
export function recommendedModels(models: ModelStatus[]): ModelStatus[] {
  const flagged = models.filter((m) => m.recommended);
  if (flagged.length) return flagged;
  const doctors = models.filter((m) => m.role === "doctor");
  const have = doctors.find((m) => m.state !== "missing");
  return have ? [have] : doctors.slice(0, 1);
}

export function summarise(models: ModelStatus[]): DownloadSummary | null {
  const rec = recommendedModels(models);
  if (rec.length === 0) return null;
  const totalGb = rec.reduce((s, m) => s + m.size_gb, 0);
  const doneGb = rec.reduce(
    (s, m) => s + (m.state === "downloading" || m.state === "missing" || m.state === "error" ? m.size_gb * m.progress : m.size_gb),
    0,
  );
  const downloading = rec.find((m) => m.state === "downloading");
  const errored = rec.find((m) => m.state === "error");
  const missing = rec.filter((m) => m.state === "missing");
  let state: DownloadSummary["state"] = "done";
  if (downloading) state = "downloading";
  else if (errored) state = "error";
  else if (missing.length) state = missing.some((m) => m.progress > 0) ? "paused" : "missing";
  return {
    state,
    progress: totalGb ? doneGb / totalGb : 1,
    totalGb,
    doneGb,
    message: downloading?.message ?? errored?.message ?? null,
    ids: rec.map((m) => m.id),
  };
}

export function AppProvider({ initialStatus, children }: { initialStatus: Status; children: ReactNode }) {
  const [status, setStatus] = useState(initialStatus);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [membersLoaded, setMembersLoaded] = useState(false);
  const [focusId, setFocusIdState] = useState<string | null>(() => localStorage.getItem(FOCUS_KEY));
  const [models, setModels] = useState<ModelStatus[]>([]);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [panel, setPanel] = useState<PanelTarget | null>(null);
  const [quickAdd, setQuickAdd] = useState<QuickAddTarget | null>(null);
  const [dataVersion, setDataVersion] = useState(0);
  const dataChanged = useCallback(() => setDataVersion((v) => v + 1), []);
  const toastId = useRef(0);

  const refreshStatus = useCallback(async () => {
    const s = await api.status();
    setStatus(s);
    return s;
  }, []);

  const refreshMembers = useCallback(async () => {
    try {
      const list = await api.members();
      setMembers(list);
      return list;
    } catch {
      return [];
    } finally {
      setMembersLoaded(true);
    }
  }, []);

  const refreshModels = useCallback(async () => {
    try {
      setModels((await api.models()) ?? []);
    } catch {
      // Settings → Advanced shows its own error; elsewhere the download summary just hides.
    }
  }, []);

  // Before the agreement the server answers only status, consent and settings (vault's
  // consent gate); the family and the models are read once it is accepted.
  const consented = status.consent_accepted;
  useEffect(() => {
    api.settings().then(setSettings).catch(() => setSettings(null));
  }, []);
  useEffect(() => {
    if (!consented) {
      setMembersLoaded(true);
      return;
    }
    void refreshMembers();
    void refreshModels();
  }, [consented, refreshMembers, refreshModels]);

  // Live model status (download progress), reconnecting quietly if the stream drops.
  useEffect(() => {
    if (!consented) return;
    const ctrl = new AbortController();
    let stopped = false;
    (async () => {
      while (!stopped) {
        try {
          for await (const ev of api.modelEvents(ctrl.signal)) {
            if (ev.event !== "model") continue;
            const m = ev.data;
            setModels((prev) => {
              const i = prev.findIndex((p) => p.id === m.id);
              if (i === -1) return [...prev, m];
              const next = prev.slice();
              next[i] = m;
              return next;
            });
            if (m.state === "ready" || m.state === "loaded") void refreshStatus().catch(() => {});
          }
        } catch {
          // fall through to retry
        }
        if (stopped) break;
        await new Promise((r) => setTimeout(r, 4000));
      }
    })();
    return () => {
      stopped = true;
      ctrl.abort();
    };
  }, [refreshStatus, consented]);

  // Units for body measurements (lab units are left as they are).
  setDisplayUnits(settings?.units ?? "metric");

  // Appearance: system, or pinned by Settings.
  useEffect(() => {
    const a = settings?.appearance ?? "system";
    if (a === "system") delete document.documentElement.dataset.appearance;
    else document.documentElement.dataset.appearance = a;
  }, [settings?.appearance]);

  const saveSettings = useCallback(async (patch: Partial<Settings>) => {
    const next = await api.updateSettings(patch);
    setSettings(next);
  }, []);

  const setFocusId = useCallback((id: string | null) => {
    setFocusIdState(id);
    if (id) localStorage.setItem(FOCUS_KEY, id);
    else localStorage.removeItem(FOCUS_KEY);
  }, []);

  // Keep focus pointing at someone real: default to "me", else the first person.
  useEffect(() => {
    if (!membersLoaded) return;
    if (focusId && members.some((m) => m.id === focusId)) return;
    const me = members.find((m) => (m.relation ?? "").toLowerCase() === "me") ?? members[0];
    setFocusId(me?.id ?? null);
  }, [members, membersLoaded, focusId, setFocusId]);

  const memberById = useCallback((id: string | null | undefined) => members.find((m) => m.id === id), [members]);

  const dismissToast = useCallback((id: number) => setToasts((t) => t.filter((x) => x.id !== id)), []);
  const toast = useCallback(
    (text: string, action?: Toast["action"]) => {
      const id = ++toastId.current;
      setToasts((t) => [...t.slice(-2), { id, text, action }]);
      setTimeout(() => dismissToast(id), action ? 7000 : 4000);
      return id;
    },
    [dismissToast],
  );

  const value = useMemo<AppState>(
    () => ({
      status,
      refreshStatus,
      settings,
      saveSettings,
      members,
      membersLoaded,
      refreshMembers,
      memberById,
      focusId,
      setFocusId,
      focus: members.find((m) => m.id === focusId),
      models,
      download: summarise(models),
      refreshModels,
      toast,
      toasts,
      dismissToast,
      panel,
      openPanel: setPanel,
      quickAdd,
      openQuickAdd: setQuickAdd,
      dataVersion,
      dataChanged,
    }),
    [status, refreshStatus, settings, saveSettings, members, membersLoaded, refreshMembers, memberById, focusId, setFocusId, models, refreshModels, toast, toasts, dismissToast, panel, quickAdd, dataVersion, dataChanged],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
