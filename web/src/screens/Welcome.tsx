// First launch: the promise, the agreement, the family, getting Haven ready, first records.
// Each step can be returned to; the download keeps going while the family is added.

import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { Member, Status } from "../api/types";
import { summarise, useApp } from "../app/state";
import { Avatar } from "../components/Avatar";
import { LabExample } from "../components/LabExample";
import { Icon } from "../components/Icon";
import { Button, Notice, Progress } from "../components/ui";
import { ageLabel, durationLabel, relationLabel } from "../lib/format";
import { errorWords, toApiError } from "../lib/hooks";
import { closeSample, openSample, supportsSource } from "../lib/shell";
import { MemberForm } from "./Family";
import { RestoreBackup } from "./Settings";

const RecordsStep = lazy(() => import("./WelcomeRecords"));

type Step = "promise" | "agreement" | "family" | "ready" | "records";
const STEPS: Step[] = ["promise", "agreement", "family", "ready", "records"];
const STEP_NAMES: { [K in Step]: string } = {
  promise: "Welcome",
  agreement: "Agreement",
  family: "Your family",
  ready: "Getting ready",
  records: "First records",
};

function Steps({ step }: { step: Step }) {
  const i = STEPS.indexOf(step);
  return (
    <ol className="welcome-steps" aria-label={`Step ${i + 1} of ${STEPS.length}: ${STEP_NAMES[step]}`}>
      {STEPS.map((s, j) => (
        <li key={s} className={j === i ? "on" : j < i ? "done" : ""} aria-hidden="true" />
      ))}
    </ol>
  );
}

function Introduction({ next }: { next: () => void }) {
  const { status: { vault } } = useApp();
  return (
    <div className="welcome-intro">
      <div>
        <span className="welcome-mark" aria-hidden="true">
          MEDIKA<span className="wordmark-dot">.</span>
        </span>
        <h1>Care begins<br />at home.</h1>
        <p className="welcome-lede">
          Keep your family’s records in one place. See what changed in your labs, ask questions and plan your next visit.
        </p>
        <ul className="welcome-promises">
          <li>
            <Icon name="lock" />
            <div>
              <strong>{vault.encrypted ? "Private by default" : "Unencrypted development vault"}</strong>
              <span>{!vault.encrypted ? "Use fictional data only. Your files and records are stored in plain text."
                : vault.key_store === "file" ? "The key is stored beside this vault. Keep the whole folder private."
                : "Encrypted on your Mac. No account or cloud required."}</span>
            </div>
          </li>
          <li>
            <Icon name="ask" />
            <div>
              <strong>Answers with your records in view</strong>
              <span>MedGemma runs on your Mac. Check answers against the original results.</span>
            </div>
          </li>
        </ul>
        <div className="intro-actions">
          <Button variant="primary" size="lg" onClick={next} data-autofocus>
            Get started <Icon name="arrowRight" />
          </Button>
          {supportsSource("openSample") && <Button onClick={openSample}>Explore a sample family</Button>}
          <RestoreBackup label="Restore from a backup" variant="quiet" />
        </div>
        <p className="intro-free">Free and open source. No ads or subscriptions.</p>
      </div>
      <LabExample />
    </div>
  );
}

function Agreement({ next, back }: { next: () => void; back?: () => void }) {
  const { refreshStatus, status } = useApp();
  const [ok, setOk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const accept = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.consent(true);
      await refreshStatus(); // opens the consent gate: the family and models load now
      next();
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="welcome-agreement">
      <h1>{status.sample ? "Meet the Rivera family" : "Before we begin"}</h1>
      <p className="welcome-lede">{status.sample
        ? "These records are fictional. Keep personal details out of this window. Changes disappear when the tour ends."
        : "Please read this. It is short, and it matters."}</p>
      <div className="agreement" tabIndex={0} aria-label="The agreement">
        <section>
          <h2>What Haven is</h2>
          <p>
            Haven keeps your family's health records on this Mac and helps you understand them. It can explain results, show how things change over time, suggest what might be going on, and help you prepare questions for your doctor.
          </p>
        </section>
        <section>
          <h2>What Haven is not</h2>
          <p>
            Haven is not a doctor and not a medical device. It cannot examine anyone, it does not diagnose, and it does not replace care from a professional who knows you. Ask your doctor or pharmacist before changing a prescribed medicine.
          </p>
        </section>
        <section>
          <h2>It can be wrong</h2>
          <p>
            Haven reads documents and writes answers with software that can make mistakes, including about numbers. Use the source links to check personal results against the originals. If something does not look right, trust your doctor and your own judgement.
          </p>
        </section>
        <section className="agreement-emergency">
          <h2>In an emergency</h2>
          <p>
            If someone may be seriously ill or hurt, call your local emergency number (911 in the US) or go to the nearest emergency room. Do not wait for Haven. If you are thinking about harming yourself, call or text 988 in the US.
          </p>
        </section>
        <section>
          <h2>Your privacy</h2>
          <p>
            Your vault and answers stay on this Mac. You can transfer selected readings, scanned pages or a visit report between Haven and your iPhone over your local network. You control downloads, backups and exports. Saved reports and files you share are outside the vault.
          </p>
        </section>
      </div>
      <label className="check">
        <input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} />
        <span>I understand that Haven gives health information, not medical advice, and that I should call for help in an emergency.</span>
      </label>
      {error ? <Notice>{error}</Notice> : null}
      <div className="welcome-actions">
        {back && <Button variant="quiet" onClick={back}>
          {status.sample ? "Close sample" : "Back"}
        </Button>}
        <Button variant="primary" size="lg" disabled={!ok} busy={busy} onClick={accept}>
          Agree and continue
        </Button>
      </div>
    </div>
  );
}

function FamilyStep({ next, back }: { next: () => void; back: () => void }) {
  const { members, membersLoaded, refreshMembers } = useApp();
  const [adding, setAdding] = useState(members.length > 0 ? false : true);
  // The family loads after the agreement: with people already there (a seeded or restored
  // Haven), close the empty form so Continue works without a Cancel first (QA).
  const settled = useRef(false);
  useEffect(() => {
    if (settled.current || !membersLoaded) return;
    if (members.length > 0) {
      settled.current = true;
      setAdding(false);
    }
  }, [membersLoaded, members.length]);
  const hasMe = members.some((m) => m.relation?.toLowerCase() === "me");
  return (
    <div className="welcome-family">
      <h1>{members.length === 0 ? "Let's start with you" : "Who else do you care for?"}</h1>
      <p className="welcome-lede">
        {members.length === 0
          ? "Just a name is enough. A birthday helps Haven give answers that fit your age."
          : "Add a partner, children, parents, anyone whose health you help look after. You can add more later."}
      </p>
      {members.length ? (
        <ul className="welcome-people">
          {members.map((m: Member) => (
            <li key={m.id}>
              <Avatar member={m} size={44} />
              <span>
                <strong>{m.name}</strong>
                <span className="soft small">{[relationLabel(m.relation), ageLabel(m.birth_date)].filter(Boolean).join(", ")}</span>
              </span>
              <Icon name="check" size={18} className="welcome-people-check" />
            </li>
          ))}
        </ul>
      ) : null}
      {adding ? (
        <div className="welcome-form">
          <MemberForm
            first={!hasMe}
            onSaved={async () => {
              await refreshMembers();
              setAdding(false);
            }}
            onCancel={members.length ? () => setAdding(false) : undefined}
            submitLabel={hasMe ? "Add to your family" : "Continue"}
          />
        </div>
      ) : (
        <Button icon="plus" onClick={() => setAdding(true)}>
          Add someone
        </Button>
      )}
      <div className="welcome-actions">
        <Button variant="quiet" onClick={back}>
          Back
        </Button>
        {/* While the form is open its own button is the one to press: never two "Continue"s. */}
        {!adding ? (
          <Button variant="primary" size="lg" disabled={members.length === 0} onClick={next}>
            {members.length > 1 ? "Continue" : "Continue with just me"}
          </Button>
        ) : null}
      </div>
    </div>
  );
}

function ReadyStep({ next, back }: { next: () => void; back: () => void }) {
  const { download, models, refreshModels, status, settings, saveSettings } = useApp();
  const [compact, setCompact] = useState(false);
  const [starting, setStarting] = useState(false);
  const main = models.find((m) => m.role === "doctor" && download?.ids.includes(m.id));
  const small = models.find((m) => m.id === "medgemma-2-e4b-q4_k_m");
  // Preview either plan locally. Only an explicit download changes the model
  // preference. Keep the same specialist helpers in both totals.
  const canChoose = download?.state === "missing" && !!settings && (!settings.doctor_model || starting) &&
    main && small && small.size_gb < main.size_gb && small.state === "missing";
  const smaller = canChoose ? summarise(models.map((m) =>
    m.role === "doctor" ? { ...m, recommended: m.id === small.id } : m,
  )) : null;
  const d = compact && smaller ? smaller : download;
  const chosen = compact && smaller ? small : main;
  const [error, setError] = useState<string | null>(null);
  const [rate, setRate] = useState<number | null>(null); // GB per second, measured here
  const lastRef = useRef<{ t: number; gb: number } | null>(null);

  useEffect(() => {
    if (!download || download.state !== "downloading") {
      lastRef.current = null;
      return;
    }
    const nowT = performance.now();
    const last = lastRef.current;
    if (last && nowT - last.t > 900) {
      const r = (download.doneGb - last.gb) / ((nowT - last.t) / 1000);
      if (r > 0) setRate((prev) => (prev ? prev * 0.7 + r * 0.3 : r));
      lastRef.current = { t: nowT, gb: download.doneGb };
    } else if (!last) lastRef.current = { t: nowT, gb: download.doneGb };
  }, [download]);

  const start = async () => {
    if (!d || starting) return;
    setStarting(true);
    setError(null);
    try {
      if (compact && smaller && small) {
        await saveSettings({ doctor_model: small.id });
      }
      for (const id of d.ids) {
        const m = models.find((x) => x.id === id);
        if (m && (m.state === "missing" || m.state === "error")) await api.downloadModel(id);
      }
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      await refreshModels();
      setStarting(false);
    }
  };
  const pause = async () => {
    for (const id of download?.ids ?? []) {
      const m = models.find((x) => x.id === id);
      if (m?.state === "downloading") await api.cancelModel(id).catch(() => {});
    }
    await refreshModels();
  };

  const pct = Math.round((d?.progress ?? 0) * 100);
  const leftGb = d ? Math.max(0, d.totalGb - d.doneGb) : 0;
  // Runtime messages read like "12.3 of 51.7 GB · about 13 minutes left"; the card already
  // shows the totals, so keep only the time.
  const fromServer = /about (.+? left)/i.exec(d?.message ?? "")?.[1];
  const eta = fromServer ? `About ${fromServer}` : rate ? durationLabel(leftGb / rate) + " left" : null;

  return (
    <div className="welcome-ready">
      <h1>{d?.state === "done" ? "Haven is ready" : d?.state === "missing" ? "Add local answers" : "Getting Haven ready"}</h1>
      <p className="welcome-lede">
        {d?.state === "done"
          ? "MedGemma is on this Mac. You can ask questions about your records even when you’re offline."
          : "Compare results, read guides and prepare reports right away. Download MedGemma for private conversations and help reading documents on this Mac."}
      </p>
      {!d ? (
        <Notice>Haven could not check what it needs to download. You can continue and try again from Settings.</Notice>
      ) : (
        <div className="ready-card">
          {smaller && download && main && small ? (
            <fieldset className="ready-models" disabled={starting}>
              <legend>Choose a download for this {status.memory_gb.toFixed(0)} GB Mac</legend>
              <div>
                {[{ model: main, plan: download, label: "Automatic" }, { model: small, plan: smaller, label: "Compact" }].map(({ model, plan, label }) => (
                  <label key={model.id} className={chosen?.id === model.id ? "chosen" : ""}>
                    <input type="radio" name="model" checked={chosen?.id === model.id} onChange={() => { setCompact(model.id === small.id); setError(null); }} />
                    <strong>{label}</strong>
                    <span className="num">{(plan.totalGb - plan.doneGb).toFixed(1)} GB</span>
                    <span className="soft">{model.name.split(" (")[0]}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          ) : chosen ? <strong>{chosen.name}</strong> : null}
          {d.state === "missing" ? null : <>
          <div className="ready-numbers">
            <span className="ready-pct num">{d.state === "done" ? "Done" : `${pct}%`}</span>
            <span className="soft">
              {d.state === "done"
                ? `${d.totalGb.toFixed(1)} GB, all on this Mac`
                : `${d.doneGb.toFixed(1)} of ${d.totalGb.toFixed(1)} GB`}
            </span>
          </div>
          <Progress value={d.progress} label="Download progress" />
          </>}
          <div className="ready-foot">
            <span className="soft">
              {d.state === "downloading"
                ? eta ?? "Working out how long this will take…"
                : d.state === "paused"
                  ? "Paused. It will pick up where it left off."
                  : d.state === "error"
                    ? d.message ?? "The download stopped. Check the internet connection and try again."
                    : d.state === "done"
                      ? "You will not need to do this again."
                      : `${leftGb.toFixed(1)} GB${d.ids.length > 1 ? " including specialist models" : ""}. ${durationLabel((leftGb * 1e9) / 12.5e6)} at 100 Mbps.`}
            </span>
            {d.state === "downloading" ? (
              <Button size="sm" variant="quiet" icon="pause" onClick={pause}>
                Pause
              </Button>
            ) : d.state === "paused" || d.state === "missing" || d.state === "error" ? (
              <Button size="sm" variant={d.state === "missing" ? "primary" : "secondary"} icon={d.state === "missing" ? "download" : "play"} busy={starting} onClick={start}>
                {d.state === "missing" ? "Start download" : d.state === "error" ? "Try again" : "Resume"}
              </Button>
            ) : null}
          </div>
        </div>
      )}
      {error ? <Notice>{error}</Notice> : null}
      {d && d.state !== "done" ? (
        <p className="ready-meanwhile">
          <Icon name="checkCircle" size={16} />
          {d.state === "downloading"
            ? "You can add records while the download runs. Ask Haven will be ready when it finishes."
            : "Continue with records only, or start the download now. You can add answers later in Settings."}
        </p>
      ) : null}
      <div className="welcome-actions">
        <Button variant="quiet" onClick={back}>
          Back
        </Button>
        <Button variant="primary" size="lg" onClick={next}>
          Continue
        </Button>
      </div>
    </div>
  );
}

export function Welcome({ onDone }: { onDone: (s: Status) => void }) {
  const { status, membersLoaded, members } = useApp();
  const [step, setStep] = useState<Step>(status.consent_accepted ? "family" : "promise");
  const go = (s: Step) => {
    setStep(s);
    document.querySelector(".welcome")?.scrollTo({ top: 0 });
  };

  // Coming back mid-way (agreement already accepted, people already added).
  useEffect(() => {
    if (membersLoaded && status.consent_accepted && members.length > 0 && step === "family") go("ready");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [membersLoaded]);

  const finish = async () => {
    try {
      const s = await api.onboarding(true);
      onDone(s);
    } catch {
      onDone({ ...status, consent_accepted: true, onboarding_done: true });
    }
  };

  if (status.sample) {
    return <div className="welcome">
      <div className="welcome-top" aria-hidden="true" />
      <div className="welcome-inner">
        <div className="welcome-step">
          <Agreement next={() => onDone({ ...status, consent_accepted: true, onboarding_done: true })}
            back={supportsSource("closeSample") ? closeSample : undefined} />
        </div>
      </div>
    </div>;
  }

  return (
    <div className="welcome">
      <div className="welcome-top" aria-hidden="true" />
      <div className={`welcome-inner welcome-${step}`}>
        {step !== "promise" ? <Steps step={step} /> : null}
        <div className="welcome-step" key={step}>
          {step === "promise" ? <Introduction next={() => go("agreement")} /> : null}
          {step === "agreement" ? <Agreement next={() => go("family")} back={() => go("promise")} /> : null}
          {step === "family" ? <FamilyStep next={() => go("ready")} back={() => go("agreement")} /> : null}
          {step === "ready" ? <ReadyStep next={() => go("records")} back={() => go("family")} /> : null}
          {step === "records" && (
            <Suspense fallback={<div role="status" className="screen-loading">Opening import tools…</div>}>
              <RecordsStep finish={finish} back={() => go("ready")} />
            </Suspense>
          )}
        </div>
      </div>
    </div>
  );
}
