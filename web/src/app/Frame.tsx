// The window: sidebar, the current screen, the side panel and toasts. Keyboard shortcuts
// live here: ⌘K ask, ⌘N add a record, ⌘, settings. Number shortcuts for sections were
// removed: they only worked for the first eight and the ⌘9/⌘10/⌘11 badges misled people.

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
  { path: "today", label: "今日", icon: "today" },
  { path: "ask", label: "问 MEDIKA", icon: "ask" },
  { path: "family", label: "家人", icon: "family" },
  { path: "records", label: "记录", icon: "records" },
  { path: "health", label: "健康", icon: "health" },
  { path: "insights", label: "可视化", icon: "trend" },
  { path: "timeline", label: "家庭时间轴", icon: "timeline" },
  { path: "medicines", label: "药品", icon: "medicines" },
  { path: "visits", label: "就诊", icon: "visits" },
  { path: "watchlist", label: "复查关注", icon: "shield" },
  { path: "scenarios", label: "健康场景", icon: "leaf" },
];

export const FOCUS_ASK_EVENT = "medika:focus-ask";
/** ⌘N, from the keyboard or the Mac app's menu: open the sidebar add menu, wherever you are. */
export const OPEN_ADD_MENU = "medika:open-add-menu";

export function useShortcuts(section: string) {
  // The Mac app's menus send ⌘K, ⌘N and ⌘, as a cancelable `medika:command` event (D57).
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
    window.addEventListener("medika:command", on);
    return () => window.removeEventListener("medika:command", on);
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
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [section]);
}

function DownloadMini() {
  const { download, status } = useApp();
  if (!download || download.state === "done") return null;
  // Once MEDIKA can answer, only a running download is worth a place in the sidebar.
  if (status.ready && download.state !== "downloading") return null;
  const pct = Math.round(download.progress * 100);
  const words =
    download.state === "downloading"
      ? `正在下载模型， ${pct}%`
      : download.state === "paused"
        ? `已暂停于 ${pct}%`
        : download.state === "error"
          ? "下载需要处理"
          : "设置问答功能";
  return (
    <a className="sidebar-download" href="#/settings/advanced" title="在设置中查看下载">
      <span className="sidebar-download-text">{words}</span>
      <span className="sidebar-download-bar" aria-hidden="true">
        <span style={{ width: `${pct}%` }} />
      </span>
    </a>
  );
}

/** Optional extras, offered once MEDIKA can answer. Downloads only on "Download". */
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
      <a className="sidebar-download" href="#/settings/advanced" title="在设置中查看下载">
        <span className="sidebar-download-text">{running.role === "clerk" ? "文档阅读器" : "精简版"}, {pct}%</span>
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
      toast("MEDIKA 无法开始下载，请在设置中重试。");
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
    <section className="sidebar-extras" aria-label="可选组件">
      <p className="sidebar-extras-title">可选模型</p>
      {list.map((m) => (
        <p key={m.id} className="sidebar-extras-line">
          {extraName(m)}，{sizeWords(m.size_gb)}，可选下载。
        </p>
      ))}
      <div className="sidebar-extras-actions">
        <button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={() => void download_()}>
          {resume ? "继续" : "下载"}
        </button>
        <button type="button" className="btn btn-sm btn-quiet" disabled={busy} onClick={() => void later()}>
          暂不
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
        <span>添加记录</span>
        <kbd className="nav-kbd" aria-hidden="true">⌘N</kbd>
      </button>
      {open ? (
        <div className="add-menu-list" role="menu" aria-label="添加记录" onKeyDown={onMenuKey}>
          <button type="button" role="menuitem" onClick={() => { setOpen(false); navigate("/add"); }}>
            <Icon name="upload" size={16} />
            添加文件…
          </button>
          <div className="add-menu-sep" role="separator">手动录入</div>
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
      else toast("没有打开的受保护档案");
    };
    window.addEventListener("medika:command", command);
    return () => window.removeEventListener("medika:command", command);
  }, [session, toast]);
  useShortcuts(section);
  const links = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!links.current || links.current.scrollWidth <= links.current.clientWidth) return;
    links.current.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [section]);
  if (session === "retry") {
    return <main className="profile-retry" role="alert">
      <h1>无法确认锁定</h1>
      <p>MEDIKA 已隐藏你的记录。请重试或退出 MEDIKA 以关闭保险库。</p>
      <button type="button" className="sidebar-add" onClick={lockProtectedProfiles}>再次尝试锁定</button>
    </main>;
  }

  return (
    <div className="frame" onDropCapture={status.sample ? e => {
      if (e.dataTransfer.types.includes("文件")) { e.preventDefault(); e.stopPropagation(); }
    } : undefined} onDragOverCapture={status.sample ? e => {
      if (e.dataTransfer.types.includes("文件")) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "none"; }
    } : undefined}>
      <a className="skip" href="#main" onClick={(e) => { e.preventDefault(); document.getElementById("main")?.focus(); }}>
        跳到正文
      </a>
      <aside className="sidebar" aria-label="MEDIKA">
        <div className="sidebar-top" />
        <a className="wordmark" href="#/today" aria-label="MEDIKA，今天">
          MEDIKA<span className="wordmark-dot">.</span>
        </a>
        <nav ref={links} className="nav" aria-label="板块">
          {status.sample && <a className={`nav-item${section === "sample" ? " on" : ""}`} href="#/sample"
            aria-current={section === "sample" ? "page" : undefined}>
            <Icon name="leaf" size={18} /><span>导览</span>
          </a>}
          {SECTIONS.map((s) => (
            <a
              key={s.path}
              href={`#/${s.path}`}
              className={`nav-item${section === s.path ? " on" : ""}`}
              aria-current={section === s.path ? "page" : undefined}
            >
              <Icon name={s.icon} size={18} />
              <span>{s.label}</span>
            </a>
          ))}
        </nav>
        <div className="sidebar-spacer" />
        {!status.sample && <>
        <DownloadMini />
        <ExtrasCard />
        <AddMenu on={section === "add"} />
        <a href="#/settings" aria-label="设置" className={`nav-item${section === "settings" ? " on" : ""}`} aria-current={section === "settings" ? "page" : undefined}>
          <Icon name="settings" size={18} />
          <span>设置</span>
        </a>
        </>}
        {session !== "closed" ? (
          <button type="button" className="profile-close" aria-label="锁定受保护档案" title="锁定受保护档案" onClick={lockProtectedProfiles}>
            <Icon name="lock" size={17} /><span>锁定受保护档案</span>
          </button>
        ) : status.sample ? null : (
        <a href="#/settings/privacy" className="privacy-badge" title="记录和回答均在此处理。查看隐私设置。">
          <Icon name={status.vault.encrypted ? "lock" : "info"} size={13} strokeWidth={1.8} />
          {!status.vault.encrypted ? "未加密保险库" : status.vault.key_store === "file" ? "本地密钥文件" : "私密 · 仅在本机"}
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
          <span>受保护档案即将锁定，请保存修改。</span>
          <button type="button" onClick={keepProfilesOpen}>保持打开</button>
        </div>}
        {toasts.map((t) => (
          <div key={t.id} className="toast">
            <span>{t.text}</span>
            {t.action ? (
              <button type="button" onClick={() => { t.action!.run(); dismissToast(t.id); }}>
                {t.action.label}
              </button>
            ) : null}
            <button type="button" className="toast-close" aria-label="关闭" onClick={() => dismissToast(t.id)}>
              <Icon name="close" size={14} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
