// "May be the same as … Same?": a record importers could not safely merge on their own
// (typed or confirmed by the person, a different start, or another strength). The person
// decides; MEDIKA never changes the existing record without them.

import { useState } from "react";
import { api } from "../api/client";
import type { HealthRecord } from "../api/types";
import { useApp } from "../app/state";
import { errorWords, toApiError } from "../lib/hooks";
import { sameAsPatch } from "../lib/merge";
import { translate } from "../lib/i18n";
import { sourceWords } from "./Panel";

export function SameAsNote({ keep, other, onDone }: { keep: HealthRecord; other: HealthRecord; onDone: () => void }) {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const run = async (f: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await f();
      toast(done);
      onDone();
    } catch (e) {
      toast(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <p className="same-as soft small" role="group" aria-label={`可能与以下相同 ${other.title}`}>
      可能与{translate(other.title)}（来自 {sourceWords(other.source)}）相同。相同？{" "}
      <button
        type="button"
        className="link-quiet"
        disabled={busy}
        onClick={() =>
          void run(async () => {
            const patch = sameAsPatch(keep, other);
            if (Object.keys(patch).length) await api.updateRecord(keep.id, patch);
            await api.deleteRecord(other.id);
          }, "合并保留")
        }
      >
        相同
      </button>{" "}
      <button
        type="button"
        className="link-quiet"
        disabled={busy}
        onClick={() =>
          void run(async () => {
            const { same_as: _a, same_as_reason: _b, ...detail } = other.detail ?? {};
            await api.updateRecord(other.id, { detail });
          }, "两项都保留")
        }
      >
        不同
      </button>
    </p>
  );
}
