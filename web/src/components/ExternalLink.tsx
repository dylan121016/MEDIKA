// The one place a click leaves MEDIKA: a source page (MedlinePlus, DailyMed). Never opened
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
          if (!(await openExternal(url))) toast(`MEDIKA 无法打开该页面。地址是 ${url}`);
        }}
      >
        {label ?? `在 ${host} 上打开`}
        <Icon name="arrowRight" size={13} />
      </button>
      {showNote ? <span className="external-note">这会打开你的网页浏览器。打开的页面可以看到你查看的主题。</span> : null}
    </span>
  );
}
