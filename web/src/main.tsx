import "@fontsource-variable/fraunces/full.css";
import "@fontsource-variable/inter";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/zh-theme.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { installChinese } from "./lib/i18n";
import { applyZhPreferences } from "./lib/zhPreferences";

async function start() {
  // Development only: `VITE_MOCK=1 pnpm dev` answers every /api call from a synthetic family.
  // The production build drops this branch entirely.
  if (import.meta.env.DEV && import.meta.env.VITE_MOCK === "1") {
    const { installMock } = await import("./mocks/server");
    installMock();
  }
  // Apply Chinese theme/font preferences and install the localisation layer
  // before React paints, so the first frame is already translated.
  applyZhPreferences();
  installChinese();
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}

void start();
