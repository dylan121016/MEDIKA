import { api } from "../api/client";
import type { Reference } from "../api/types";
import { longDate } from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { Markdown } from "./Answer";
import { ExternalLink } from "./ExternalLink";
import { ErrorNote, Loading } from "./ui";

export function ReferenceView({ id }: { id: string }) {
  const ref = useResource<Reference>((s) => api.reference(id, s), [id]);
  if (ref.loading) return <Loading>正在打开参考资料…</Loading>;
  if (ref.error || !ref.data) {
    return (
      <div className="record-view">
        <p>
          这是 MEDIKA 保存在这台 Mac 上、用于通俗解释事物的背景资料。现在无法打开它。
        </p>
        <ErrorNote message={errorWords(ref.error)} onRetry={ref.reload} />
      </div>
    );
  }
  return (
    <div className="record-view">
      <p className="soft small">
        From {ref.data.source}
        {ref.data.updated ? `, updated ${longDate(ref.data.updated)}` : ""}. Kept on this Mac.
      </p>
      <Markdown md={ref.data.summary_md} ctx={null} />
      {ref.data.url ? <ExternalLink url={ref.data.url} /> : null}
      {/National Library of Medicine|Source:/i.test(ref.data.summary_md) ? null : (
        <p className="soft small ref-attribution">
          {/medlineplus/i.test(ref.data.source) ? "来源：MedlinePlus，美国国家医学图书馆。" : `来源: ${ref.data.source}.`}
        </p>
      )}
    </div>
  );
}
