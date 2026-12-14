// One locked view everywhere (QA): a load that fails because the profile is locked shows the
// unlock form, not a generic "Try again".

import type { ApiError } from "../api/client";
import { useApp } from "../app/state";
import { errorWords } from "../lib/hooks";
import { UnlockCard } from "../screens/Family";
import { ErrorNote } from "./ui";

export function LoadError({ error, memberId, onRetry }: { error: ApiError | null | undefined; memberId?: string | null; onRetry: () => void }) {
  const { memberById, refreshMembers } = useApp();
  const m = memberById(memberId);
  if (error?.code === "locked" && m) {
    return (
      <UnlockCard
        member={m}
        onUnlocked={async () => {
          await refreshMembers();
          onRetry();
        }}
      />
    );
  }
  return <ErrorNote message={errorWords(error)} onRetry={onRetry} />;
}
