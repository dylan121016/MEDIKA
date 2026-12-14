// Medicines: what each person takes now, what it is for, and what they took before.
// Haven explains medicines; it never says to start, stop or change one (design §5.6).

import { useState } from "react";
import { api } from "../api/client";
import type { HealthRecord, MedicineCheck, MedicineLookup, Member } from "../api/types";
import { useApp } from "../app/state";
import { Avatar, WhoSwitcher } from "../components/Avatar";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote, Loading, PageHeader, Sheet } from "../components/ui";
import { UnlockCard } from "./Family";
import { firstName, isLockedNow, longDate, possessive, present, frequencyWords } from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { dedupeMedicines, foldSameAs, mergeAllergies } from "../lib/merge";
import { SameAsNote } from "../components/SameAs";
import { askHaven, navigate, type Route } from "../lib/router";
import { ExternalLink } from "../components/ExternalLink";
import { labelText, looksLikeTable, medName } from "../lib/labels";

/** The label's source; the DailyMed page opens only when asked. */
function SourceLine({ source, url }: { source?: string | null; url?: string | null }) {
  if (!source) return null;
  return (
    <div className="label-source">
      <span>{source}</span>
      {url ? <ExternalLink url={url} /> : null}
    </div>
  );
}

/** One medicine's label: what it is for, warnings, side effects (GET /api/medicines/lookup). */
export function LabelSheet({ name, onClose }: { name: string | null; onClose: () => void }) {
  const res = useResource<MedicineLookup | null>((sig) => (name ? api.medicineLookup(name, sig) : Promise.resolve(null)), [name]);
  const d = res.data;
  return (
    <Sheet open={!!name} onClose={onClose} title={name ?? ""} subtitle="What the label says" wide>
      {res.loading ? (
        <Loading>Opening the label…</Loading>
      ) : res.error ? (
        <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
      ) : d ? (
        <div className="label-sheet">
          {d.found ? (
            <>
              {d.label_title ? <p className="soft small">{d.label_title}</p> : null}
              {d.sections.map((sec, i) => (
                <section key={i} className="label-section">
                  <h3>{sec.title}</h3>
                  <blockquote>{labelText(sec.text)}</blockquote>
                </section>
              ))}
              <SourceLine source={d.source} url={d.url} />
            </>
          ) : null}
          <p className="label-note">
            <Icon name="info" size={16} />
            {d.note}
          </p>
          {/* No label for this form on the Mac: the full label can still be looked up (opens only on click). */}
          {!d.found && d.url ? (
            <div className="label-source">
              <ExternalLink url={d.url} label="Search the full label on DailyMed" />
            </div>
          ) : null}
        </div>
      ) : null}
    </Sheet>
  );
}

/** What the labels of a person's current medicines say about each other. Never "safe". */
function LabelCheck({ member, count }: { member: Member; count: number }) {
  const res = useResource<MedicineCheck>((sig) => api.medicineCheck(member.id, sig), [member.id, count]);
  if (count < 2) return null;
  const d = res.data;
  return (
    <section className="label-check" aria-label="What the labels say about taking these together">
      <h3>What the labels say about taking these together</h3>
      {res.loading ? (
        <Loading>Reading the labels…</Loading>
      ) : res.error ? (
        <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
      ) : d ? (
        <>
          {d.available ? (
            d.passages.length ? (
              <ul className="passages">
                {d.passages.map((p, i) => (
                  <li key={i} className={p.says_no_change ? "is-no-change" : ""}>
                    <p className="passage-head">
                      <strong>{p.between.join(" and ")}</strong>
                      <span className="soft small">
                        {p.says_no_change ? "The label says no change is needed. " : ""}
                        {[p.section, p.heading && !/^\s*[\d.]+\s/.test(p.heading) ? p.heading : null].filter(Boolean).join(", ")}
                      </span>
                    </p>
                    {looksLikeTable(p.text) ? (
                      <p className="soft small">This part of the label is a table of measurements; the full label shows it as printed.</p>
                    ) : (
                      <blockquote>{labelText(p.text)}</blockquote>
                    )}
                    <SourceLine source={p.source} url={p.url} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="passages-none">
                The labels we have do not mention these together. That is not the same as safe; your pharmacist can check.
              </p>
            )
          ) : null}
          {d.available && d.medicines.some((m) => !m.found) ? (
            <p className="soft small">
              No label on this Mac for {d.medicines.filter((m) => !m.found).map((m) => m.name).join(", ")}.
            </p>
          ) : null}
          <p className="label-note">
            <Icon name="info" size={16} />
            {d.note}
          </p>
        </>
      ) : null}
    </section>
  );
}

function MedCard({ r, member, onLabel, same, onChanged }: { r: HealthRecord; member: Member; onLabel: (name: string) => void; same?: HealthRecord; onChanged?: () => void }) {
  const { openPanel } = useApp();
  const raw = r.detail as { dose?: string; frequency?: string; reason?: string; prescriber?: string };
  const d = { dose: present(raw.dose), frequency: present(raw.frequency), reason: present(raw.reason), prescriber: present(raw.prescriber) };
  const who = member.relation?.toLowerCase() === "me" ? "I am" : `${firstName(member.name)} is`;
  return (
    <li className="med-card">
      <div className="med-card-head">
        <span className="med-card-icon" aria-hidden="true">
          <Icon name="medicines" size={18} />
        </span>
        <div>
          <h3>{medName(r.title).name}</h3>
          {(() => {
            const dose = d.dose && /[a-z]/i.test(String(d.dose)) ? String(d.dose) : medName(r.title).strength;
            return dose ? <span className="med-dose num">{dose}</span> : null;
          })()}
        </div>
      </div>
      <dl className="med-facts">
        {d.frequency ? (
          <div>
            <dt>How</dt>
            <dd>{frequencyWords(d.frequency)}</dd>
          </div>
        ) : null}
        {d.reason ? (
          <div>
            <dt>For</dt>
            <dd>{d.reason}</dd>
          </div>
        ) : null}
        <div>
          <dt>Since</dt>
          <dd>{longDate(r.occurred_at) || "Not recorded"}</dd>
        </div>
        {d.prescriber || r.provider ? (
          <div>
            <dt>From</dt>
            <dd>{d.prescriber ?? r.provider}</dd>
          </div>
        ) : null}
      </dl>
      <div className="med-actions">
        <Button
          size="sm"
          variant="quiet"
          icon="ask"
          onClick={() => askHaven(member.id, `${who} taking ${r.title}${d.dose ? ` ${d.dose}` : ""}. What is it for, and what side effects should we watch for?`)}
        >
          Ask about it
        </Button>
        <Button size="sm" variant="quiet" onClick={() => onLabel(r.title)}>
          The label
        </Button>
        <Button size="sm" variant="quiet" onClick={() => openPanel({ kind: "record", id: r.id, label: r.title })}>
          Details
        </Button>
      </div>
      {same ? <SameAsNote keep={r} other={same} onDone={() => onChanged?.()} /> : null}
    </li>
  );
}

function PersonMeds({ member, solo }: { member: Member; solo: boolean }) {
  const { refreshMembers, openQuickAdd } = useApp();
  const [label, setLabel] = useState<string | null>(null);
  const res = useResource<HealthRecord[]>(
    async (s) => (isLockedNow(member) ? [] : (await api.records({ member_id: member.id, kind: ["medication", "allergy"], limit: 200 }, s)).items),
    [member.id, member.unlocked],
  );
  const folded = foldSameAs((res.data ?? []).filter((r) => r.kind === "medication"));
  const meds = dedupeMedicines(folded.shown);
  const now = meds.filter((r) => r.status === "active");
  const past = meds.filter((r) => r.status !== "active");
  const allergies = mergeAllergies((res.data ?? []).filter((r) => r.kind === "allergy"));
  const name = member.relation?.toLowerCase() === "me" ? "You" : firstName(member.name);

  return (
    <section className="med-person">
      {!solo ? (
        <header className="med-person-head">
          <Avatar member={member} size={36} />
          <h2>{member.name}</h2>
        </header>
      ) : null}
      {isLockedNow(member) ? (
        solo ? <UnlockCard member={member} onUnlocked={() => void refreshMembers()} /> : <p className="soft small"><Icon name="lock" size={13} /> Locked. <a href={`#/family/${member.id}`}>Open {possessive(firstName(member.name))} profile</a> to unlock it.</p>
      ) : res.loading && !res.data ? (
        <Loading>Opening {possessive(name.toLowerCase() === "you" ? "your" : name)} medicines…</Loading>
      ) : res.error ? (
        <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
      ) : (
        <>
          {allergies.length ? (
            <p className="med-allergies">
              <Icon name="allergy" size={15} />
              <span>
                Allergic to <strong>{allergies.map((a) => (present(a.detail.reaction) ? `${a.title} (${String(a.detail.reaction).toLowerCase()})` : a.title)).join(", ")}</strong>
              </span>
            </p>
          ) : null}
          {now.length ? (
            <ul className="med-grid">
              {now.map((r) => (
                <MedCard key={r.id} r={r} member={member} onLabel={setLabel} same={folded.candidates.get(r.id)} onChanged={res.reload} />
              ))}
            </ul>
          ) : (
            <p className="soft med-none">
              {name === "You" ? "You are not" : `${name} is not`} taking anything that Haven knows of.{" "}
              <button type="button" className="link-quiet" onClick={() => openQuickAdd({ kind: "medication", memberId: member.id })}>
                Add a medicine
              </button>
            </p>
          )}
          <LabelCheck member={member} count={now.length} />
          {past.length ? (
            <details className="med-past">
              <summary>
                Past medicines <span className="soft">({past.length})</span>
              </summary>
              <ul>
                {past.map((r) => (
                  <li key={r.id}>
                    <strong>{r.title}</strong>
                    <span className="soft small">
                      {[present(r.detail.dose) ?? "", r.occurred_at ? `${longDate(r.occurred_at)} to ${longDate(r.ended_at) || "unknown"}` : "", r.summary].filter(Boolean).join(". ")}
                    </span>
                  </li>
                ))}
              </ul>
            </details>
          ) : null}
        </>
      )}
      <LabelSheet name={label} onClose={() => setLabel(null)} />
    </section>
  );
}

export function Medicines({ route }: { route: Route }) {
  const { members, membersLoaded, openQuickAdd } = useApp();
  const memberId = route.query.get("member");
  const shown = memberId ? members.filter((m) => m.id === memberId) : members;
  return (
    <div className="page">
      <PageHeader
        title="Medicines"
        actions={
          <>
            <Button icon="plus" onClick={() => openQuickAdd({ kind: "medication", memberId })}>
              Add a medicine
            </Button>
            <WhoSwitcher members={members} value={memberId} onChange={(id) => navigate("/medicines", { member: id }, true)} allowFamily prefix="For" />
          </>
        }
      >
        What everyone takes now and what it is for. Haven explains medicines but never suggests starting, stopping or changing one; ask your doctor or pharmacist first.
      </PageHeader>
      {!membersLoaded ? (
        <Loading />
      ) : shown.length === 0 ? (
        <EmptyState icon="medicines" title="No one here yet" action={<Button onClick={() => navigate("/family")}>Add someone</Button>} />
      ) : (
        <div className="med-people">
          {shown.map((m) => (
            <PersonMeds key={m.id} member={m} solo={!!memberId} />
          ))}
        </div>
      )}
      <p className="med-add soft small">
        Missing something? <a href="#/add">Add a prescription label photo or a portal download</a> and Haven will add it here.
      </p>
    </div>
  );
}
