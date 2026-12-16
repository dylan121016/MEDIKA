// Global quick jump bar. Click the top search box or press ⌘K / Ctrl+K to
// open; type to filter sections and lab tests, then Enter to navigate.
// A lightweight, self-contained addition — it does not alter existing screens.

import { useEffect, useMemo, useRef, useState } from "react";
import { Icon, type IconName } from "./Icon";
import { navigate } from "../lib/router";

type Target = { label: string; hint: string; icon: IconName; go: () => void };

const SECTIONS: { label: string; path: string; icon: IconName; keys: string }[] = [
  { label: "今日", path: "/today", icon: "today", keys: "today 今日 首页 home" },
  { label: "问 Haven", path: "/ask", icon: "ask", keys: "ask 问 问答 提问" },
  { label: "家人", path: "/family", icon: "family", keys: "family 家人 成员" },
  { label: "记录", path: "/records", icon: "records", keys: "records 记录 档案" },
  { label: "健康", path: "/health", icon: "health", keys: "health 健康 化验 趋势" },
  { label: "药品", path: "/medicines", icon: "medicines", keys: "medicines 药品 药物" },
  { label: "就诊", path: "/visits", icon: "visits", keys: "visits 就诊 看诊" },
  { label: "设置", path: "/settings", icon: "settings", keys: "settings 设置" },
];

const TESTS: { label: string; keys: string }[] = [
  { label: "糖化血红蛋白 A1c", keys: "a1c hemoglobin 糖化 血红蛋白" },
  { label: "铁蛋白", keys: "ferritin 铁蛋白 iron" },
  { label: "血红蛋白", keys: "hemoglobin hgb 血红蛋白" },
  { label: "血压", keys: "blood pressure 血压 bp" },
  { label: "血糖", keys: "glucose 血糖 blood sugar" },
  { label: "胆固醇", keys: "cholesterol ldl hdl 胆固醇" },
  { label: "维生素 D", keys: "vitamin d 维生素" },
  { label: "eGFR 肾功能", keys: "egfr kidney 肾功能 肾" },
  { label: "甲状腺功能", keys: "thyroid tsh 甲状腺" },
  { label: "体重", keys: "weight 体重" },
];

const OPEN_EVENT = "haven:open-quickbar";

export function openQuickBar(): void {
  window.dispatchEvent(new Event(OPEN_EVENT));
}

export function QuickBar() {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const on = () => setOpen(true);
    window.addEventListener(OPEN_EVENT, on);
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((v) => !v);
      } else if (e.key === "Escape") {
        setOpen(false);
      }
    };
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener(OPEN_EVENT, on);
      window.removeEventListener("keydown", key);
    };
  }, []);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActive(0);
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [open]);

  const targets = useMemo<Target[]>(() => {
    const q = query.trim().toLowerCase();
    const out: Target[] = SECTIONS
      .filter((s) => !q || s.label.toLowerCase().includes(q) || s.keys.includes(q))
      .map((s) => ({ label: s.label, hint: "跳转到板块", icon: s.icon, go: () => navigate(s.path) }));
    if (q) {
      for (const t of TESTS) {
        if (t.label.toLowerCase().includes(q) || t.keys.includes(q)) {
          out.push({
            label: t.label,
            hint: "查找检验项目",
            icon: "flask",
            go: () => navigate("/health", { q: encodeURIComponent(t.label) }),
          });
        }
      }
    }
    return out;
  }, [query]);

  useEffect(() => { setActive(0); }, [query]);

  const choose = (t: Target | undefined) => {
    if (!t) return;
    setOpen(false);
    t.go();
  };

  return (
    <>
      <button type="button" className="quickbar-trigger" onClick={() => setOpen(true)} aria-label="快捷搜索">
        <Icon name="search" size={16} />
        <span>搜索或跳转…</span>
        <kbd>⌘K</kbd>
      </button>
      {open ? (
        <div className="quickbar-scrim" onMouseDown={(e) => e.target === e.currentTarget && setOpen(false)}>
          <div className="quickbar" role="dialog" aria-label="快捷搜索">
            <div className="quickbar-input">
              <Icon name="search" size={18} />
              <input
                ref={inputRef}
                value={query}
                placeholder="搜索板块或检验项目…"
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, targets.length - 1)); }
                  else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
                  else if (e.key === "Enter") { e.preventDefault(); choose(targets[active]); }
                }}
              />
              <kbd>Esc</kbd>
            </div>
            <ul className="quickbar-list">
              {targets.length ? targets.map((t, i) => (
                <li key={t.label + i}>
                  <button
                    type="button"
                    className={i === active ? "on" : ""}
                    onMouseEnter={() => setActive(i)}
                    onClick={() => choose(t)}
                  >
                    <Icon name={t.icon} size={17} />
                    <span className="quickbar-label">{t.label}</span>
                    <span className="quickbar-hint">{t.hint}</span>
                  </button>
                </li>
              )) : (
                <li className="quickbar-empty">没有匹配项</li>
              )}
            </ul>
          </div>
        </div>
      ) : null}
    </>
  );
}
