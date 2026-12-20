// The import tools are only needed on the last step of setup.
import { useMemo, useState } from "react";
import { useApp } from "../app/state";
import { Button } from "../components/ui";
import { firstName } from "../lib/format";
import { DropZone, ImportList, ImportNavContext, Review, SourceGuides, nextWaiting, type ImportNav } from "./AddRecord";

export default function RecordsStep({ finish, back }: { finish: () => Promise<void>; back: () => void }) {
  const { members } = useApp();
  const me = members.find((m) => m.relation?.toLowerCase() === "me") ?? members[0];
  const [busy, setBusy] = useState(false);
  const [count, setCount] = useState(0);
  // The router is not mounted during setup: the review opens here, and finishing it comes
  // back to this step (owner P1: "Check them" did nothing).
  const [reviewing, setReviewing] = useState<string | null>(null);
  const closeReview = () => {
    setReviewing(null);
    document.querySelector(".welcome")?.scrollTo({ top: 0 });
  };
  const nav = useMemo<ImportNav>(
    () => ({
      openReview: (id) => {
        setReviewing(id);
        document.querySelector(".welcome")?.scrollTo({ top: 0 });
      },
      finishReview: async (id, batch) => {
        const next = await nextWaiting(id, batch);
        if (next) setReviewing(next.id);
        else closeReview();
      },
      exitReview: closeReview,
      addPerson: null,
      backHref: null,
    }),
    [],
  );
  if (reviewing)
    return (
      <ImportNavContext.Provider value={nav}>
        <div className="welcome-records welcome-review">
          <Button variant="quiet" size="sm" icon="chevronLeft" onClick={closeReview}>
            返回添加记录
          </Button>
          <Review key={reviewing} id={reviewing} />
        </div>
      </ImportNavContext.Provider>
    );
  return (
    <ImportNavContext.Provider value={nav}>
    <div className="welcome-records">
      <h1>添加你的第一批记录</h1>
      <p className="welcome-lede">
        添加 Apple Health 导出文件、门户下载文件、化验报告或处方照片。在依赖这些结果前，请核对所属人员和结果内容。
      </p>
      <DropZone memberId={me?.id ?? null} compact onImported={(n) => setCount((c) => c + n)} />
      {/* Always: what was added earlier in setup (even before a restart) and still waits. */}
      <ImportList compact />
      <SourceGuides />
      <div className="welcome-actions">
        <Button variant="quiet" onClick={back}>
          返回
        </Button>
        <Button
          variant="primary"
          size="lg"
          busy={busy}
          onClick={async () => {
            setBusy(true);
            await finish();
          }}
        >
          {count ? "打开 MEDIKA" : "暂时跳过"}
        </Button>
      </div>
      {me ? <p className="soft small welcome-who">你在此添加的记录将归入{firstName(me.name)}。之后可以更改记录归属。</p> : null}
    </div>
    </ImportNavContext.Provider>
  );
}
