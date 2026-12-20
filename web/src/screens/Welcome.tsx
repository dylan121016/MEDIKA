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
  promise: "欢迎",
  agreement: "协议",
  family: "你的家人",
  ready: "正在准备",
  records: "首次记录",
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
        <h1>关爱从这里开始<br />，从家开始。</h1>
        <p className="welcome-lede">
          把全家人的记录集中放在一处。查看化验结果的变化、提出问题，并规划下次就诊。
        </p>
        <ul className="welcome-promises">
          <li>
            <Icon name="lock" />
            <div>
              <strong>{vault.encrypted ? "默认私密" : "未加密的开发用保险库"}</strong>
              <span>{!vault.encrypted ? "仅使用虚构数据。你的文件和记录以纯文本存储。"
                : vault.key_store === "file" ? "密钥存储在此保险库旁边。请保持整个文件夹私密。"
                : "在本机加密，无需账号或云服务。"}</span>
            </div>
          </li>
          <li>
            <Icon name="ask" />
            <div>
              <strong>结合你的记录查看回答</strong>
              <span>MedGemma 在你的 Mac 上运行。请将答案与原始结果核对。</span>
            </div>
          </li>
        </ul>
        <div className="intro-actions">
          <Button variant="primary" size="lg" onClick={next} data-autofocus>
            开始使用 <Icon name="arrowRight" />
          </Button>
          {supportsSource("openSample") && <Button onClick={openSample}>体验示例家庭</Button>}
          <RestoreBackup label="从备份恢复" variant="quiet" />
        </div>
        <p className="intro-free">免费开源。无广告，无订阅。</p>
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
      <h1>{status.sample ? "认识林家" : "开始之前"}</h1>
      <p className="welcome-lede">{status.sample
        ? "这些记录均为虚构。请勿在此窗口输入个人信息。导览结束后修改将消失。"
        : "请阅读以下内容，篇幅不长但很重要。"}</p>
      <div className="agreement" tabIndex={0} aria-label="使用协议">
        <section>
          <h2>MEDIKA 是什么</h2>
          <p>
            MEDIKA 将你家人的健康记录保存在这台 Mac 上，并帮助你理解它们。它可以解读化验结果、展示随时间的变化、提示可能的原因，并帮你准备要问医生的问题。
          </p>
        </section>
        <section>
          <h2>MEDIKA 不是什么</h2>
          <p>
            MEDIKA 不是医生，也不是医疗器械。它无法为任何人做检查、不作诊断，也不能替代了解你的专业医护人员的诊疗。更改处方药前，请先咨询医生或药师。
          </p>
        </section>
        <section>
          <h2>它可能出错</h2>
          <p>
            MEDIKA 通过软件读取文档并生成回答，软件可能出错，包括数字方面的错误。请通过来源链接将个人结果与原始报告核对。如有任何不对劲，请以医生的判断和你自己的判断为准。
          </p>
        </section>
        <section className="agreement-emergency">
          <h2>遇到紧急情况</h2>
          <p>
            如果有人可能身患重病或受伤，请拨打当地急救电话（中国大陆为 120）或前往最近的急诊室，不要等待。如果你有伤害自己的想法，请拨打心理援助热线（中国大陆：400-161-9995）或联系当地急救服务。
          </p>
        </section>
        <section>
          <h2>你的隐私</h2>
          <p>
            你的保险库和问答内容都保留在这台 Mac 上。你可以通过本地网络在 MEDIKA 和 iPhone 之间传输选定的读数、扫描页面或就诊报告。下载、备份和导出都由你掌控。已保存的报告和你分享的文件不在保险库内。
          </p>
        </section>
      </div>
      <label className="check">
        <input type="checkbox" checked={ok} onChange={(e) => setOk(e.target.checked)} />
        <span>我理解 MEDIKA 提供的是健康信息，而非医疗建议；遇到紧急情况时，我会呼叫求助。</span>
      </label>
      {error ? <Notice>{error}</Notice> : null}
      <div className="welcome-actions">
        {back && <Button variant="quiet" onClick={back}>
          {status.sample ? "关闭导览" : "返回"}
        </Button>}
        <Button variant="primary" size="lg" disabled={!ok} busy={busy} onClick={accept}>
          同意并继续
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
      <h1>{members.length === 0 ? "先从你开始" : "你还关心哪些人？"}</h1>
      <p className="welcome-lede">
        {members.length === 0
          ? "只需填写姓名即可，生日有助于 MEDIKA 给出符合年龄的回答。"
          : "可添加伴侣、子女、父母，以及任何你帮忙照看健康的人，之后还能继续添加。"}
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
            submitLabel={hasMe ? "添加到家人" : "继续"}
          />
        </div>
      ) : (
        <Button icon="plus" onClick={() => setAdding(true)}>
          添加成员
        </Button>
      )}
      <div className="welcome-actions">
        <Button variant="quiet" onClick={back}>
          返回
        </Button>
        {/* While the form is open its own button is the one to press: never two "Continue"s. */}
        {!adding ? (
          <Button variant="primary" size="lg" disabled={members.length === 0} onClick={next}>
            {members.length > 1 ? "继续" : "只添加我自己"}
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
      <h1>{d?.state === "done" ? "MEDIKA 已就绪" : d?.state === "missing" ? "添加本地问答" : "正在准备 MEDIKA"}</h1>
      <p className="welcome-lede">
        {d?.state === "done"
          ? "MedGemma 已在本机。即使离线，你也可以就自己的记录提问。"
          : "可立即对比结果、阅读指南并准备报告。下载 MedGemma 即可在本机进行私密对话并辅助阅读文档。"}
      </p>
      {!d ? (
        <Notice>MEDIKA 无法检查需要下载的内容。你可以继续，并在设置中重试。</Notice>
      ) : (
        <div className="ready-card">
          {smaller && download && main && small ? (
            <fieldset className="ready-models" disabled={starting}>
              <legend>Choose a download for this {status.memory_gb.toFixed(0)} GB Mac</legend>
              <div>
                {[{ model: main, plan: download, label: "自动" }, { model: small, plan: smaller, label: "紧凑" }].map(({ model, plan, label }) => (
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
            <span className="ready-pct num">{d.state === "done" ? "完成" : `${pct}%`}</span>
            <span className="soft">
              {d.state === "done"
                ? `${d.totalGb.toFixed(1)} GB, all on this Mac`
                : `${d.doneGb.toFixed(1)} of ${d.totalGb.toFixed(1)} GB`}
            </span>
          </div>
          <Progress value={d.progress} label="下载进度" />
          </>}
          <div className="ready-foot">
            <span className="soft">
              {d.state === "downloading"
                ? eta ?? "正在计算所需时间…"
                : d.state === "paused"
                  ? "已暂停，将从中断处继续。"
                  : d.state === "error"
                    ? d.message ?? "下载已停止，请检查网络连接后重试。"
                    : d.state === "done"
                      ? "之后无需再次操作。"
                      : `${leftGb.toFixed(1)} GB${d.ids.length > 1 ? " including specialist models" : ""}. ${durationLabel((leftGb * 1e9) / 12.5e6)} at 100 Mbps.`}
            </span>
            {d.state === "downloading" ? (
              <Button size="sm" variant="quiet" icon="pause" onClick={pause}>
                暂停
              </Button>
            ) : d.state === "paused" || d.state === "missing" || d.state === "error" ? (
              <Button size="sm" variant={d.state === "missing" ? "primary" : "secondary"} icon={d.state === "missing" ? "download" : "play"} busy={starting} onClick={start}>
                {d.state === "missing" ? "开始下载" : d.state === "error" ? "重试" : "继续"}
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
            ? "下载期间你可以添加记录，完成后即可使用问答功能。"
            : "可仅使用记录功能，或立即开始下载。之后也能在设置中添加问答功能。"}
        </p>
      ) : null}
      <div className="welcome-actions">
        <Button variant="quiet" onClick={back}>
          返回
        </Button>
        <Button variant="primary" size="lg" onClick={next}>
          继续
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
            <Suspense fallback={<div role="status" className="screen-loading">正在打开导入工具…</div>}>
              <RecordsStep finish={finish} back={() => go("ready")} />
            </Suspense>
          )}
        </div>
      </div>
    </div>
  );
}
