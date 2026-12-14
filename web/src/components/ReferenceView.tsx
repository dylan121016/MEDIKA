import { api } from "../api/client";
import type { Reference } from "../api/types";
import { longDate } from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { Markdown } from "./Answer";
import { ExternalLink } from "./ExternalLink";
import { ErrorNote, Loading } from "./ui";

export function ReferenceView({ id }: { id: string }) {
  const ref = useResource<Reference>((s) => api.reference(id, s), [id]);
  if (ref.loading) return <Loading>Opening the reference…</Loading>;
  if (ref.error || !ref.data) {
    return (
      <div className="record-view">
        <p>
          This is background reading Haven keeps on this Mac, used to explain things in plain words. It could not be opened just now.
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
          {/medlineplus/i.test(ref.data.source) ? "Source: MedlinePlus, National Library of Medicine." : `Source: ${ref.data.source}.`}
        </p>
      )}
    </div>
  );
}
