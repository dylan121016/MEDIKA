// Today brings the selected person's question, lab history and next visit together.
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { api } from "../api/client";
import type { HealthRecord, LabSeries, Overview, Visit } from "../api/types";
import { FOCUS_ASK_EVENT } from "../app/Frame";
import { useApp } from "../app/state";
import { Avatar, AvatarRow } from "../components/Avatar";
import { RangeBar } from "../components/Charts";
import { LabEntry } from "../components/LabEntry";
import { LabLibrary } from "../components/LabLibrary";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote } from "../components/ui";
import { MemberDialog } from "./Family";
import { labTitle, medName } from "../lib/labels";
import { AttachButton, AttachmentChips, droppedFiles, pastedFiles, useChatAttachments, whoseRecords } from "../components/Attach";
import {
  dayLine,
  firstName,
  flagWords,
  doseLine,
  isDiscuss,
  isLockedNow,
  isoDate,
  possessive,
  recordValue,
  relativeDay,
  relativeDayInline,
  shortDate,
  seriesForDisplay,
  today,
} from "../lib/format";
import { dedupeMedicines, foldSameAs } from "../lib/merge";
import { errorWords, useResource } from "../lib/hooks";
import { askHaven, href, navigate } from "../lib/router";
import { QuickLookup } from "../components/QuickLookup";
import { LabSpotlight } from "../components/LabReview";
import { measured, readingIds, reviewRows, when } from "../lib/labs";

const TODAY_DROP = "haven:today-drop";

function AskBox({ memberId, labs }: { memberId: string | null; labs: LabSeries[] }) {
  const [text, setText] = useState("");
  const [over, setOver] = useState(false);
  const ref = useRef<HTMLTextAreaElement>(null);
  const { focus, status, download } = useApp();
  const first = useMemo(() => reviewRows(labs)[0], [labs]);
  const att = useChatAttachments(focus);
  const [book, setBook] = useState(!status.ready);
  const [query, typeQuery] = useState("");
  const [lookup, setLookup] = useState("");
  const [dropHint, setDropHint] = useState(false);
  const quick = book || !status.ready;

  useEffect(() => {
    const on = () => ref.current ? ref.current.focus() : navigate("/ask", { member: memberId });
    window.addEventListener(FOCUS_ASK_EVENT, on);
    return () => window.removeEventListener(FOCUS_ASK_EVENT, on);
  }, [memberId]);
  // Files dropped anywhere on Today join the question (QA: a drop outside the box did nothing).
  useEffect(() => {
    const on = (e: Event) => {
      const files = (e as CustomEvent<File[]>).detail;
      if (files?.length) {
        if (quick || status.sample) { setDropHint(true); return; }
        void att.add(files);
        ref.current?.focus();
      }
    };
    window.addEventListener(TODAY_DROP, on);
    return () => window.removeEventListener(TODAY_DROP, on);
  }, [att.add, quick, status.sample]); // eslint-disable-line react-hooks/exhaustive-deps

  const send = () => {
    if (quick) {
      setLookup(query.trim());
      return;
    }
    const q = text.trim();
    if (att.busy) return;
    const ready = att.items.filter((x) => x.state === "ready");
    if (!q && !ready.length) {
      ref.current?.focus();
      return;
    }
    // The photos and files go with the question into the conversation it opens.
    askHaven(memberId, q, [], true, ready);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };
  const installing = download?.state === "downloading";
  const clearLookup = () => { typeQuery(""); setLookup(""); setDropHint(false); ref.current?.focus(); };
  const starter = (message: string) => {
    setText(message);
    ref.current?.focus();
  };
  const who = focus ? (focus.relation?.toLowerCase() === "me" ? "you" : firstName(focus.name)) : "anyone";
  return (
    <form
      className={`today-ask${quick ? " is-lookup" : ""}${over ? " is-over" : ""}`}
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("文件")) {
          e.preventDefault();
          setOver(true);
        }
      }}
      onDragLeave={(e) => e.currentTarget === e.target && setOver(false)}
      onDrop={(e) => {
        const files = droppedFiles(e);
        if (!files.length) return;
        e.preventDefault();
        e.stopPropagation();
        setOver(false);
        if (quick || status.sample) { setDropHint(true); return; }
        void att.add(files);
      }}
    >
      <div className="today-ask-top">
        <div className="question-modes" role="group" aria-label="提问模式">
          {status.ready && <button type="button" aria-pressed={!quick} onClick={() => {
            setBook(false); setLookup(""); typeQuery(""); setDropHint(false); ref.current?.focus();
          }}><Icon name="ask" size={18} />问 MEDIKA</button>}
          {status.ready ? <button type="button" aria-pressed={quick} disabled={att.busy || !!att.items.length} onClick={() => {
            setBook(true); setDropHint(false); ref.current?.focus();
          }}><Icon name="book" size={17} />快速查询</button> :
            <span className="today-ask-label"><Icon name="book" size={19} />快速查询</span>}
        </div>
        <span className="today-ask-hint">
          <Icon name="lock" size={14} /> {quick ? "在本机运行 · 不读取记录或聊天历史" :
            isLockedNow(focus) ? "档案已锁定" : `Uses ${whoseRecords(focus)} 记录 · On this Mac`}
        </span>
      </div>
      <textarea
        id="today-ask"
        ref={ref}
        rows={1}
        value={quick ? query : text}
        aria-label={quick ? "快速查询" : "问 MEDIKA"}
        maxLength={quick ? 4000 : undefined}
        autoComplete="off"
        spellCheck={false}
        onChange={e => {
          setDropHint(false);
          if (quick) { typeQuery(e.target.value); setLookup(""); }
          else setText(e.target.value);
        }}
        onKeyDown={onKey}
        onPaste={(e) => {
          const files = pastedFiles(e);
          if (files.length) {
            e.preventDefault();
            if (quick || status.sample) setDropHint(true);
            else void att.add(files);
          }
        }}
        placeholder={quick ? "查询健康主题、症状或化验项目…" : `询问 ${who === "you" ? "your" : possessive(who)} 结果, medicines or symptoms…`}
      />
      {dropHint && <p className="soft small" role="status">此视图仅支持文字，未添加文件。</p>}
      {quick ? <>
        <div className="today-ask-foot">
          <div className="today-prompts">
            {!query && ["改善睡眠", "喉咙痛", "烧心", "什么是糖化血红蛋白（A1c）？"].map(topic =>
              <button type="button" key={topic} onClick={() => { typeQuery(topic); setLookup(topic); }}>{topic}</button>)}
            {query && <button type="button" onClick={clearLookup}>清除</button>}
          </div>
          <button type="submit" className="send-btn" aria-label="搜索健康资料库" disabled={!query.trim()}>
            <Icon name="search" size={18} />
          </button>
        </div>
        {lookup && <QuickLookup key={lookup} question={lookup} clear={clearLookup} />}
        {!status.ready && !status.sample && <div className="quick-setup">
          <span>想针对自己的记录进行对话吗？</span>
          <a href="#/settings/advanced">{installing ? `正在下载 model · ${Math.round(download.progress * 100)}%` : "设置问答功能"}</a>
        </div>}
      </> : <>
      <AttachmentChips items={att.items} onRemove={att.remove} />
      <div className="today-ask-foot">
        {!status.sample && <AttachButton onFiles={(f) => void att.add(f)} />}
        <div className="today-prompts">
          {!text && !att.items.length && <>
            <button type="button" onClick={() => starter("可能是什么原因引起的？什么时候需要就医？\n我的症状：")}>描述症状</button>
            <button type="button" onClick={() => starter("我应该向药师咨询什么")}>核对药品</button>
          </>}
          {!text && !att.items.length && first && status.ready ? <button type="button" onClick={() => askHaven(memberId,
            `请用通俗的话解释选中的${first.series.title}结果？下次就诊我应该问什么？`, readingIds([first]))}>
            解释{first.series.title}
          </button> : null}
          {!status.sample && !text && !att.items.length && memberId ? <a href={href("/add", { member: memberId })}>导入报告</a> : null}
        </div>
        <button type="submit" className="send-btn" aria-label="提问" disabled={(!text.trim() && !att.items.some((x) => x.state === "ready")) || att.busy}>
          <Icon name="send" size={18} strokeWidth={2} />
        </button>
      </div>
      </>}
    </form>
  );
}

function Section({ title, action, children }: { title: string; action?: { label: string; href: string }; children: React.ReactNode }) {
  return (
    <section className="today-section">
      <header>
        <h2>{title}</h2>
        {action ? (
          <a className="link-quiet" href={action.href}>
            {action.label}
          </a>
        ) : null}
      </header>
      {children}
    </section>
  );
}

function ResultRow({ r }: { r: HealthRecord }) {
  const { openPanel } = useApp();
  const discuss = isDiscuss(r.flag);
  return (
    <li>
      <button type="button" className="result-row" onClick={() => openPanel({ kind: "record", id: r.id, label: r.title })}>
        <span className="result-row-name">
          <span>{labTitle(r)}</span>
          <span className="soft small">{shortDate(r.occurred_at)}</span>
        </span>
        <span className={`result-row-value num${discuss ? " is-discuss" : ""}`}>{recordValue(r)}</span>
        <span className="result-row-bar">
          {r.value_num != null && (r.ref_low != null || r.ref_high != null) ? (
            <RangeBar value={r.value_num} low={r.ref_low} high={r.ref_high} flag={r.flag} unit={r.unit} />
          ) : (
            <span className="soft small">{r.flag === "normal" ? "正常" : ""}</span>
          )}
        </span>
      </button>
    </li>
  );
}

function VisitCard({ v, showWho }: { v: Visit; showWho?: boolean }) {
  const { memberById } = useApp();
  const who = showWho ? memberById(v.member_id) : undefined;
  const days = relativeDay(v.visit_date);
  return (
    <a className="visit-card" href={href(`/visits/${v.id}`)}>
      <span className="visit-card-date">
        <span className="visit-card-month">{shortDate(v.visit_date).split(" ")[0]}</span>
        <span className="visit-card-day num">{(v.visit_date ?? "").slice(8, 10).replace(/^0/, "")}</span>
      </span>
      <span className="visit-card-text">
        <strong>{v.title}</strong>
        {who ? (
          <span className="visit-card-who">
            <Avatar member={who} size={18} />
            For {who.relation?.toLowerCase() === "me" ? "you" : firstName(who.name)}
          </span>
        ) : null}
        <span className="soft">
          {[v.clinician, v.clinician ? relativeDayInline(v.visit_date) : days].filter(Boolean).join(", ")}
        </span>
        <span className="visit-card-cta">{v.brief_md ? "打开摘要" : "准备摘要"}</span>
      </span>
    </a>
  );
}

function Below({ memberId, series }: { memberId: string; series: LabSeries[] }) {
  const { memberById, openQuickAdd, status } = useApp();
  const member = memberById(memberId);
  const ov = useResource<Overview>((s) => api.overview(memberId, s), [memberId]);
  const visits = useResource<Visit[]>(() => api.visits(memberId), [memberId]);
  const familyVisits = useResource<Visit[]>(() => api.visits(), []);
  const name = member ? (member.relation?.toLowerCase() === "me" ? "you" : firstName(member.name)) : "";

  const discuss = useMemo(() => {
    const items: { id: string; text: string; sub: string; ask?: string; ids?: string[] }[] = [];
    // Only the latest result of each kind counts; an old flag that has since settled does not.
    // Home readings (typed or from Apple Health) count too: a blood sugar of 250 is worth raising.
    for (const r of reviewRows(series)) {
      if (isDiscuss(r.point.flag)) {
        items.push({
          id: r.point.record_id ?? r.series.key,
          text: r.series.title,
          sub: `${measured(r.point, r.series.unit)}. ${flagWords(r.point.flag)}. ${when(r.point)}.`,
          ask: `请解释这个${r.series.title}结果？`,
          ids: readingIds([r]),
        });
      }
    }
    for (const r of dedupeByTitle([...(series.length ? [] : ov.data?.recent_labs ?? []), ...Object.values(ov.data?.vitals ?? {})])) {
      if (isDiscuss(r.flag)) {
        items.push({ id: r.id, text: labTitle(r), sub: `${recordValue(r)}. ${flagWords(r.flag)}.`, ask: `请解释这个${r.title}结果（${recordValue(r)}）？`, ids: r.kind === "lab" ? [r.id] : [] });
      }
    }
    const v = visits.data?.filter((x) => x.questions?.length && (!x.visit_date || x.visit_date >= isoDate(today())))
      .sort((a, b) => (a.visit_date || "9999").localeCompare(b.visit_date || "9999"))[0];
    for (const q of v?.questions ?? []) {
      items.push({ id: q, text: q, sub: `来自「${v?.title}」` });
    }
    return items;
  }, [ov.data, visits.data, series]);

  if (isLockedNow(member)) {
    return (
      <div className="today-below">
        <EmptyState icon="lock" title={`${possessive(firstName(member!.name))}的档案已锁定`} action={<Button onClick={() => navigate(`/family/${member!.id}`)}>解锁</Button>}>
          <p>解锁后即可在此查看结果、药品和就诊。</p>
        </EmptyState>
      </div>
    );
  }
  if (ov.error) {
    return (
      <div className="today-below">
        <ErrorNote message={errorWords(ov.error)} onRetry={ov.reload} />
      </div>
    );
  }
  if (!ov.data) return <div className="today-below today-below-loading" aria-hidden="true" />;

  const o = ov.data;
  const soonest = (list: Visit[]) =>
    list.filter((v) => (v.visit_date ?? "") >= isoDate(today())).sort((a, b) => (a.visit_date ?? "").localeCompare(b.visit_date ?? ""))[0];
  const upcoming = soonest(visits.data ?? []) ?? o.upcoming_visit ?? null;
  // Nothing booked for this person: the family's next visit is still worth seeing here.
  const familyNext = upcoming ? null : soonest(familyVisits.data ?? []) ?? null;
  // Lab results first; with none yet, the latest home measurements.
  const vitals = Object.values(o.vitals).sort((a, b) => (b.occurred_at ?? "").localeCompare(a.occurred_at ?? ""));
  const onlyVitals = o.recent_labs.length === 0 && vitals.length > 0;
  const labs = (onlyVitals || series.length ? vitals : dedupeByTitle(o.recent_labs)).slice(0, 5);
  const total = Object.values(o.counts).reduce((s, n) => s + n, 0);
  const empty = !series.length && labs.length === 0 && o.medications.length === 0 && !upcoming && total === 0;

  if (empty) {
    return (
      <div className="today-below">
        <section className="first-record">
          <h2>{name === "you" ? "开始建立你的健康记录" : `Start ${possessive(name)} health record`}</h2>
          <div>
            <button type="button" onClick={() => navigate("/add", { member: memberId })}>
              <Icon name="records" size={22} />
              <span><strong>导入报告</strong><span>支持 PDF、化验表格、照片或患者门户下载文件。</span></span>
              <Icon name="chevronRight" size={17} />
            </button>
            <button type="button" onClick={() => openQuickAdd({ kind: "measurement", memberId })}>
              <Icon name="health" size={22} />
              <span><strong>记录测量值</strong><span>长期跟踪体重、血压等指标。</span></span>
              <Icon name="chevronRight" size={17} />
            </button>
          </div>
          <div className="first-extras">
            <LabEntry memberId={memberId} label="输入或粘贴化验结果" />
            <LabLibrary memberId={memberId} labs={series} label="查询检验项目" />
            <a className="trend-link" href={href("/add", { member: memberId })}>连接 Apple 健康或查看门户说明 <Icon name="arrowRight" size={16} /></a>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="today-below">
      {series.length > 0 && <LabSpotlight list={series} memberId={memberId} />}
      <div className="today-grid">
        {(!series.length || vitals.length > 0) && <Section
          title={onlyVitals || series.length ? "近期测量" : "近期结果"}
          action={onlyVitals || series.length ? { label: "趋势", href: href("/health", { member: memberId, kind: "vital" }) } : { label: "全部结果", href: href("/health", { member: memberId }) }}
        >
          {labs.length ? (
            <ul className="result-list">
              {labs.map((r) => (
                <ResultRow key={r.id} r={r} />
              ))}
            </ul>
          ) : (
            <p className="soft">暂无结果。你添加的化验报告会显示在这里。</p>
          )}
        </Section>}

        <div className="today-side">
          <Section title="下次就诊" action={{ label: "就诊", href: "#/visits" }}>
            {upcoming ? (
              <VisitCard v={upcoming} />
            ) : familyNext ? (
              <VisitCard v={familyNext} showWho />
            ) : (
              <a className="quiet-card" href={href("/visits", { new: "1", member: memberId })}>
                <Icon name="calendarPlus" size={20} />
                <span>
                  <strong>暂无预约</strong>
                  <span className="soft">添加就诊，MEDIKA 会帮你准备。</span>
                </span>
              </a>
            )}
          </Section>

          <Section title="药品" action={{ label: "全部药品", href: href("/medicines", { member: memberId }) }}>
            {o.medications.length ? (
              <ul className="med-mini">
                {dedupeMedicines(foldSameAs(o.medications).shown).map((m) => (
                  <li key={m.id}>
                    <span className="med-mini-icon" aria-hidden="true">
                      <Icon name="medicines" size={16} />
                    </span>
                    <span>
                      <strong>{medName(m.title).name}</strong>
                      <span className="soft small">
                        {doseLine(m.detail)}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="soft">暂无药品记录。</p>
            )}
          </Section>
        </div>
      </div>

      <Section title="与医生讨论的问题">
        {discuss.length ? (
          <ul className="discuss-list">
            {discuss.map((d, i) => (
              <li key={`${i}-${d.id}`}>
                {d.ask ? <span className="discuss-mark" aria-hidden="true" /> : <Icon name="question" size={16} className="discuss-q" />}
                <span className="discuss-text">
                  <strong>{d.text}</strong>
                  <span className="soft small">{d.sub}</span>
                </span>
                {d.ask && status.ready ? (
                  <Button size="sm" variant="quiet" onClick={() => askHaven(memberId, d.ask!, d.ids)}>
                    询问此事
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="soft discuss-none">
            最新结果的异常标记，以及你为就诊保存的问题，会显示在这里。
          </p>
        )}
      </Section>
    </div>
  );
}

function dedupeByTitle(rs: HealthRecord[]): HealthRecord[] {
  const seen = new Set<string>();
  return rs.filter((r) => (seen.has(r.title) ? false : (seen.add(r.title), true)));
}

function PersonalToday({ memberId }: { memberId: string | null }) {
  const { focus, status } = useApp();
  const locked = isLockedNow(focus);
  const results = useResource<LabSeries[]>(
    async (signal) => memberId && !locked ? (await api.labs(memberId, "lab", signal)).map(seriesForDisplay) : [],
    [memberId, locked],
  );
  const series = locked ? [] : results.data ?? [];
  return (
    <>
      <AskBox memberId={memberId} labs={series} />
      {!status.ready && (series.length > 0 || !memberId) && <div className="quick-tests"><LabLibrary memberId={memberId} labs={series} label="查询检验项目" /></div>}
      {results.error && !locked && <ErrorNote message={errorWords(results.error)} onRetry={results.reload} />}
      {memberId && <Below memberId={memberId} series={series} />}
    </>
  );
}

export function Today() {
  const { members, membersLoaded, focusId, focus, setFocusId, refreshMembers, status } = useApp();
  const [adding, setAdding] = useState(false);
  const d = today();
  const greeting = d.getHours() < 12 ? "早上好" : d.getHours() < 18 ? "下午好" : "晚上好";
  const title = !focus ? "今日" : focus.relation?.toLowerCase() === "me"
    ? `${greeting}, ${firstName(focus.name)}` : `${possessive(firstName(focus.name))} health`;

  return (
    <div
      className="today"
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("文件")) e.preventDefault();
      }}
      onDrop={(e) => {
        const files = droppedFiles(e);
        if (!files.length) return;
        e.preventDefault();
        window.dispatchEvent(new CustomEvent(TODAY_DROP, { detail: files }));
      }}
    >
      <section className="today-hero">
        <div>
          <p className="today-date">{dayLine(d)}</p>
          <h1 className="today-line">{title}</h1>
        </div>

        {membersLoaded && members.length === 0 ? (
          <div className="today-nobody">
            <p>先添加你自己，再添加你关心的人。</p>
            <Button variant="primary" icon="plus" onClick={() => setAdding(true)}>
              添加自己
            </Button>
          </div>
        ) : (
          <AvatarRow members={members} value={focusId} onChange={setFocusId} onAdd={status.sample ? undefined : () => setAdding(true)} />
        )}

      </section>

      <PersonalToday key={focusId ?? "new"} memberId={focusId} />

      <MemberDialog
        open={adding}
        onClose={() => setAdding(false)}
        onSaved={async (m) => {
          await refreshMembers();
          setFocusId(m.id);
          setAdding(false);
        }}
        first={members.length === 0}
      />
    </div>
  );
}

