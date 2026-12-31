// Local (per-browser) Chinese presentation preferences. Kept in localStorage
// so no server schema change is needed; applied to <html> as data attributes
// that zh-theme.css consumes.

export type ZhTheme = "notion" | "medika" | "clay" | "indigo" | "plum";

const THEME_KEY = "medika.zhTheme";
const FONT_KEY = "medika.cjkFont";

export function readZhTheme(): ZhTheme {
  try {
    const v = localStorage.getItem(THEME_KEY);
    if (v === "notion" || v === "clay" || v === "indigo" || v === "plum" || v === "medika") return v;
  } catch { /* storage disabled */ }
  return "notion";
}

export function readCjkFont(): boolean {
  try {
    return localStorage.getItem(FONT_KEY) === "1";
  } catch { /* storage disabled */ }
  // Default on: the UI is now Chinese, so use a CJK-aware stack by default.
  return true;
}

export function applyZhPreferences(): void {
  const root = document.documentElement;
  const theme = readZhTheme();
  if (theme === "medika") root.removeAttribute("data-zh-theme");
  else root.setAttribute("data-zh-theme", theme);
  if (readCjkFont()) root.setAttribute("data-font", "cjk");
  else root.removeAttribute("data-font");
}

export function setZhTheme(theme: ZhTheme): void {
  try { localStorage.setItem(THEME_KEY, theme); } catch { /* ignore */ }
  applyZhPreferences();
}

export function setCjkFont(on: boolean): void {
  try { localStorage.setItem(FONT_KEY, on ? "1" : "0"); } catch { /* ignore */ }
  applyZhPreferences();
}

export const ZH_THEMES: { value: ZhTheme; label: string }[] = [
  { value: "notion", label: "默认" },
  { value: "medika", label: "潮汐绿" },
  { value: "clay", label: "暖陶土" },
  { value: "indigo", label: "靛蓝" },
  { value: "plum", label: "梅紫" },
];
