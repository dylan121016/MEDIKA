// The one place a click leaves Haven: a source page (MedlinePlus, DailyMed). Never opened
// automatically; the first time in a session it says what opening it means.

import { useState } from "react";
import { useApp } from "../app/state";
import { openExternal } from "../lib/shell";
import { Icon } from "./Icon";

let explained = false;

export function ExternalLink({ url, label }: { url: string; label?: string }) {
  const { toast } = useApp();
  const [showNote] = useState(!explained);
  let host = url;
  try {
    host = new URL(url).hostname.replace(/^www\./, "");
  } catch {
    // keep the raw text
  }
  return (
    <span className="external">
      <button
        type="button"
        className="link-quiet small external-link"
        onClick={async () => {
          explained = true;
          if (!(await openExternal(url))) toast(`Haven could not open that page. The address is ${url}`);
        }}
      >
        {label ?? `Open on ${host}`}
        <Icon name="arrowRight" size={13} />
      </button>
      {showNote ? <span className="external-note">This opens your web browser. The page you open can see which topic you looked at.</span> : null}
    </span>
  );
}
