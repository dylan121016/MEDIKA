// The window: sidebar, the current screen, the side panel and toasts. Keyboard shortcuts
// live here: ⌘K ask, ⌘1–8 sections, ⌘N add a record, ⌘, settings.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Icon, type IconName } from "../components/Icon";
import { SampleNotice } from "../screens/Sample";
import { SidePanel } from "../components/Panel";
import { QUICK_KINDS, QuickAddSheet } from "../components/QuickAdd";
import { api } from "../api/client";
import { clearNotNow, extraName, extrasToOffer, readNotNow, saveNotNow, sizeWords } from "../lib/extras";
import { navigate, parseHash } from "../lib/router";
import { footerLine, useApp } from "./state";
import { keepProfilesOpen, lockProtectedProfiles, useProfileSession } from "../lib/profileSession";
import { QuickBar, openQuickBar } from "../components/QuickBar";

export const SECTIONS: { path: string; label: string; icon: IconName }[] = [
  { path: "today", label: "Today", icon: "today" },
  { path: "ask", label: "Ask Haven", icon: "ask" },
  { path: "family", label: "Family", icon: "family" },
  { path: "records", label: "Records", icon: "records" },
  { path: "health", label: "Health", icon: "health" },
  { path: "insights", label: "Insights", icon: "trend" },
  { path: "timeline", label: "Timeline", icon: "timeline" },
  { path: "medicines", label: "Medicines", icon: "medicines" },
  { path: "visits", label: "Visits", icon: "visits" },
  { path: "watchlist", label: "Watchlist", icon: "shield" },
  { path: "scenarios", label: "Scenarios", icon: "leaf" },
];

export const FOCUS_ASK_EVENT = "haven:focus-ask";
/** ⌘N, from the keyboard or the Mac app's menu: open the sidebar add menu, wherever you are. */
export const OPEN_ADD_MENU = "haven:open-add-menu";

function isTyping(el: EventTarget | null): boolean {
  const t = el as HTMLElement | null;
  return !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
}

export function useShortcuts(section: string) {
  // The Mac app's menus send ⌘K, ⌘N and ⌘, as a cancelable `haven:command` event (D57).
  useEffect(() => {
    const on = (e: Event) => {
      const cmd = (e as CustomEvent<{ command?: string }>).detail?.command;
      if (cmd === "ask") {
        e.preventDefault();
        openQuickBar();
      } else if (cmd === "add-record") {
        e.preventDefault();
        window.dispatchEvent(new Event(OPEN_ADD_MENU));
      } else if (cmd === "settings") {
        e.preventDefault();
        navigate("/settings");
      }
    };
    window.addEventListener("haven:command", on);
    return () => window.removeEventListener("haven:command", on);
  }, [section]);

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.altKey) return;
      const k = e.key.toLowerCase();
      if (k === "k") {
        e.preventDefault();
        openQuickBar();
      } else if (k === "n" && !e.shiftKey) {
        e.preventDefault();
        window.dispatchEvent(new Event(OPEN_ADD_MENU));
      } else if (k === ",") {
        e.preventDefault();
        navigate("/settings");
      } else if (/^[1-8]$/.test(k) && !isTyping(e.target)) {
        e.preventDefault();
        navigate("/" + SECTIONS[Number(k) - 1]!.path);
      } else if (/^[1-8]$/.test(k)) {
        e.preventDefault();
        navigate("/" + SECTIONS[Number(k) - 1]!.path);
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [section]);
}

function DownloadMini() {
  const { download, status } = useApp();
  if (!download || download.state === "done") return null;
  // Once Haven can answer, only a running download is worth a place in the sidebar.
  if (status.ready && download.state !== "downloading") return null;
  const pct = Math.round(download.progress * 100);
  const words =
    download.state === "downloading"
      ? `Downloading models, ${pct}%`
      : download.state === "paused"
        ? `Paused at ${pct}%`
        : download.state === "error"
          ? "Download needs attention"
          : "Set up Ask Haven";
  return (
    <a className="sidebar-download" href="#/settings/advanced" title="See the download in Settings">
      <span className="sidebar-download-text">{words}</span>
      <span className="sidebar-download-bar" aria-hidden="true">
        <span style={{ width: `${pct}%` }} />
      </span>
    </a>
  );
}

/** Optional extras, offered once Haven can answer. Downloads only on "Download". */
function ExtrasCard() {
  const { models, status, download, refreshModels, toast } = useApp();
  const [notNow, setNotNow] = useState(readNotNow);
  const [busy, setBusy] = useState(false);
  if (!status.ready || (download && download.state === "downloading")) return null;
  const list = extrasToOffer(models, notNow);
  if (!list.length) return null;
  const running = list.find((m) => m.state === "downloading");
  if (running) {
    const pct = Math.round(running.progress * 100);
    return (
      <a className="sidebar-download" href="#/settings/advanced" title="See the download in Settings">
        <span className="sidebar-download-text">{running.role === "clerk" ? "Document reader" : "Lighter version"}, {pct}%</span>
        <span className="sidebar-download-bar" aria-hidden="true">
          <span style={{ width: `${pct}%` }} />
        </span>
      </a>
    );
  }
  const resume = list.some((m) => m.progress > 0);
  const download_ = async () => {
    setBusy(true);
    try {
      for (const m of list) clearNotNow(m.id);
      await api.startFollowups(list.map((m) => m.id));
    } catch {
      toast("Haven could not start the download. Try again in Settings.");
    } finally {
      setBusy(false);
      void refreshModels();
    }
  };
  const later = async () => {
    const ids = list.map((m) => m.id);
    saveNotNow(ids);
    setNotNow(readNotNow());
    // The server remembers it too, and drops any half-finished download.
    for (const id of ids) await api.deleteModel(id).catch(() => {});
    void refreshModels();
  };
  return (
    <section className="sidebar-extras" aria-label="Optional extras">
      <p className="sidebar-extras-title">Optional models</p>
      {list.map((m) => (
        <p key={m.id} className="sidebar-extras-line">
          {extraName(m)}, {sizeWords(m.size_gb)}. Optional.
        </p>
      ))}
      <div className="sidebar-extras-actions">
        <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => void download_()}>
          {resume ? "Resume" : "Download"}
        </button>
        <button type="button" className="btn btn-sm btn-quiet" disabled={busy} onClick={() => void later()}>
          Not now
        </button>
      </div>
    </section>
  );
}

/** The person whose page is open (Family/<id>, or ?member=), so "Add" starts with them. */
function memberInView(): string | null {
  const r = parseHash(window.location.hash);
  if (r.path[0] === "family" && r.path[1]) return r.path[1];
  return r.query.get("member");
}

/** "+ Add a record": files, or one thing by hand. */
function AddMenu({ on }: { on: boolean }) {
  const { openQuickAdd } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const on = () => setOpen(true); // the effect below focuses its first item
    window.addEventListener(OPEN_ADD_MENU, on);
    return () => window.removeEventListener(OPEN_ADD_MENU, on);
  }, []);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      ref.current?.querySelector<HTMLElement>(".sidebar-add")?.focus(); // never drop focus to the page
    };
    window.addEventListener("mousedown", off);
    window.addEventListener("keydown", esc);
    ref.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    return () => {
      window.removeEventListener("mousedown", off);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);
  const onMenuKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = Array.from(ref.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? []);
    const i = items.indexOf(document.activeElement as HTMLElement);
    items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length]?.focus();
  };
  return (
    <div className="add-menu" ref={ref}>
      <button
        type="button"
        className={`sidebar-add${on ? " on" : ""}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <Icon name="plus" size={18} />
        <span>Add a record</span>
        <kbd className="nav-kbd" aria-hidden="true">⌘N</kbd>
      </button>
      {open ? (
        <div className="add-menu-list" role="menu" aria-label="Add a record" onKeyDown={onMenuKey}>
          <button type="button" role="menuitem" onClick={() => { setOpen(false); navigate("/add"); }}>
            <Icon name="upload" size={16} />
            Add files…
          </button>
          <div className="add-menu-sep" role="separator">By hand</div>
          {QUICK_KINDS.map((k) => (
            <button key={k.kind} type="button" role="menuitem" onClick={() => { setOpen(false); openQuickAdd({ kind: k.kind, memberId: memberInView() }); }}>
              <Icon name={k.icon} size={16} />
              {k.label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function Frame({ section, children }: { section: string; children: ReactNode }) {
  const { toast, toasts, dismissToast, settings, members, status } = useApp();
  const session = useProfileSession(members.some(m => m.locked && m.unlocked), settings?.profile_lock_minutes ?? 5);
  useEffect(() => {
    const command = (e: Event) => {
      if ((e as CustomEvent).detail?.command !== "lock-profiles") return;
      e.preventDefault();
      if (session !== "closed") lockProtectedProfiles();
      else toast("No protected profiles are open");
    };
    window.addEventListener("haven:command", command);
    return () => window.removeEventListener("haven:command", command);
  }, [session, toast]);
  useShortcuts(section);
  const links = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!links.current || links.current.scrollWidth <= links.current.clientWidth) return;
    links.current.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [section]);
  if (session === "retry") {
    return <main className="profile-retry" role="alert">
      <h1>Couldn’t confirm the lock</h1>
      <p>Haven has hidden your records. Try again or quit Haven to close the vault.</p>
      <button type="button" className="sidebar-add" onClick={lockProtectedProfiles}>Try locking again</button>
    </main>;
  }

  return (
    <div className="frame" onDropCapture={status.sample ? e => {
      if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); e.stopPropagation(); }
    } : undefined} onDragOverCapture={status.sample ? e => {
      if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "none"; }
    } : undefined}>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>
        Skip to content
      </a>
      <aside className="sidebar" aria-label="MEDIKA">
        <div className="sidebar-top" />
        <a className="wordmark" href="#/today" aria-label="MEDIKA, Today">
          MEDIKA<span className="wordmark-dot">.</span>
        </a>
        <nav ref={links} className="nav" aria-label="Sections">
          {status.sample && <a className={`nav-item${section === "sample" ? " on" : ""}`} href="#/sample"
            aria-current={section === "sample" ? "page" : undefined}>
            <Icon name="leaf" size={18} /><span>Tour</span>
          </a>}
          {SECTIONS.map((s, i) => (
            <a
              key={s.path}
              href={`#/${s.path}`}
              className={`nav-item${section === s.path ? " on" : ""}`}
              aria-current={section === s.path ? "page" : undefined}
            >
              <Icon name={s.icon} size={18} />
              <span>{s.label}</span>
              <kbd className="nav-kbd" aria-hidden="true">⌘{i + 1}</kbd>
            </a>
          ))}
        </nav>
        <div className="sidebar-spacer" />
        {!status.sample && <>
        <DownloadMini />
        <ExtrasCard />
        <AddMenu on={section === "add"} />
        <a href="#/settings" aria-label="Settings" className={`nav-item${section === "settings" ? " on" : ""}`} aria-current={section === "settings" ? "page" : undefined}>
          <Icon name="settings" size={18} />
          <span>Settings</span>
        </a>
        </>}
        {session !== "closed" ? (
          <button type="button" className="profile-close" aria-label="Lock protected profiles" title="Lock protected profiles" onClick={lockProtectedProfiles}>
            <Icon name="lock" size={17} /><span>Lock protected profiles</span>
          </button>
        ) : status.sample ? null : (
        <a href="#/settings/privacy" className="privacy-badge" title="Records and answers are processed here. See privacy settings.">
          <Icon name={status.vault.encrypted ? "lock" : "info"} size={13} strokeWidth={1.8} />
          {!status.vault.encrypted ? "Unencrypted vault" : status.vault.key_store === "file" ? "Local key file" : "Private · On device"}
        </a>)}
      </aside>
      <main className="main" id="main" tabIndex={-1}>
        <div className="main-top">
          <QuickBar />
        </div>
        {status.sample && <SampleNotice />}
        {children}
        <footer className="disclaimer">{footerLine(settings?.emergency_number)}</footer>
      </main>
      <SidePanel />
      <QuickAddSheet />
      <div className="toasts" aria-live="polite">
        {session === "expiring" && <div className="toast">
          <span>Protected profiles will lock soon. Save any edits.</span>
          <button type="button" onClick={keepProfilesOpen}>Keep open</button>
        </div>}
        {toasts.map((t) => (
          <div key={t.id} className="toast">
            <span>{t.text}</span>
            {t.action ? (
              <button type="button" onClick={() => { t.action!.run(); dismissToast(t.id); }}>
                {t.action.label}
              </button>
            ) : null}
            <button type="button" className="toast-close" aria-label="Dismiss" onClick={() => dismissToast(t.id)}>
              <Icon name="close" size={14} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
