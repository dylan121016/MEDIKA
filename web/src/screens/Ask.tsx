// Ask Haven: the conversation. Who it is about, attachments (drag and drop too), the
// emergency card first, a status line while Haven reads, the answer streamed in two parts
// with source chips, the answer card, and the second-look mark.

import { useCallback, useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import { ApiError, api, fileUrl } from "../api/client";
import { chipFromImport, AttachButton, AttachmentChips, attachmentWords, pastedFiles, AttachmentImage, useChatAttachments, whoseRecords, type ChatAttachment } from "../components/Attach";
import type { AnswerCard, Conversation, Emergency, Import, Member, Message, SecondLook, SourceRef, Suggestion } from "../api/types";
import { FOCUS_ASK_EVENT } from "../app/Frame";
import { footerLine, useApp } from "../app/state";
import { AnswerBody, AnswerCardView, AnswerSources, EmergencyCard, SecondLookMark, useChipContext } from "../components/Answer";
import { ComparisonVisit } from "../components/AnswerEvidence";
import { Avatar, FamilyGlyph, WhoSwitcher } from "../components/Avatar";
import { Icon, type IconName } from "../components/Icon";
import { Button, IconButton, Notice, Working } from "../components/ui";
import { firstName, whenShort } from "../lib/format";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { askHaven, COMPARE_READINGS, href, navigate, type Route } from "../lib/router";
import { UnlockCard } from "./Family";
import { GettingReady } from "../components/GettingReady";

interface Turn {
  key: string;
  user: { content: string; attachments: ChatAttachment[]; labIds?: string[] };
  answer: LiveAnswer;
}

interface LiveAnswer {
  emergency: Emergency | null;
  sources: SourceRef[];
  member: Member | null;
  answeredFor?: string | null;
  model?: string | null;
  status: string | null;
  text: string;
  summary: AnswerCard | null;
  secondLook: SecondLook | null;
  checking: boolean;
  error: string | null;
  /** "locked": the person's profile is locked; offer Unlock instead of Try again. */
  errorCode?: string | null;
  /** Who the question was sent about (member_id), to notice when Haven answers about someone else. */
  askedFor?: string | null;
  /** "Answering about Rosa" / "… the whole family", from brain's status line. */
  switchNote?: string | null;
  /** A file sent with the question that Haven is still reading before it answers. */
  waitingFor?: string | null;
  done: boolean;
  stopped: boolean;
}


const blank = (): LiveAnswer => ({
  emergency: null,
  sources: [],
  member: null,
  status: null,
  text: "",
  summary: null,
  secondLook: null,
  checking: false,
  error: null,
  done: false,
  stopped: false,
});

/** The more serious of two cards: never step down from "emergency" to "urgent". */
function worse(a: Emergency | null, b: Emergency | null): Emergency | null {
  if (!a) return b;
  if (!b) return a;
  return a.level === "emergency" && b.level === "urgent" ? a : b;
}

/** Saved messages as turns. The emergency card is stored on the user message (and may be
 *  on the answer too): it shows whenever the conversation does, answer or not. */
export function fromSaved(messages: Message[]): Turn[] {
  const turns: Turn[] = [];
  for (const m of messages) {
    if (m.role === "user") {
      turns.push({
        key: m.id,
        user: {
          content: m.content,
          labIds: m.sources?.flatMap((s) => s.kind === "lab" && s.record_id ? [s.record_id] : []),
          attachments: m.attachments.map((id) => ({ key: id, kind: "image", name: "Photo", url: fileUrl(id), file_id: id, import_id: null, state: "ready", member: "" })),
        },
        answer: { ...blank(), emergency: m.emergency ?? null, done: true },
      });
    } else {
      const last = turns[turns.length - 1];
      const prev = last && !last.answer.text ? last.answer.emergency : null;
      const a: LiveAnswer = {
        ...blank(),
        emergency: worse(prev, m.emergency ?? null),
        sources: m.sources,
        text: m.content,
        summary: m.summary ?? null,
        secondLook: m.second_look ?? null,
        answeredFor: m.answered_for ?? null,
        model: m.model,
        done: true,
      };
      if (last && !last.answer.text) last.answer = a;
      else turns.push({ key: m.id, user: { content: "", attachments: [] }, answer: a });
    }
  }
  return turns;
}

// ---------------------------------------------------------------- conversation list

function ConversationList({
  conversations,
  activeId,
  onDelete,
  onPick,
  onNew,
}: {
  conversations: Conversation[] | undefined;
  activeId: string | null;
  onDelete: (c: Conversation) => void;
  onPick: () => void;
  onNew: () => void;
}) {
  const { memberById } = useApp();
  return (
    <nav className="conv-list" aria-label="Conversations">
      <Button
        variant="secondary"
        icon="plus"
        className="conv-new"
        onClick={() => {
          onNew();
          onPick();
          setTimeout(() => window.dispatchEvent(new Event(FOCUS_ASK_EVENT)), 30);
        }}
      >
        New conversation
      </Button>
      {conversations === undefined ? null : conversations.length === 0 ? (
        <p className="soft small conv-empty">Your conversations will be kept here, on this Mac.</p>
      ) : (
        <ul>
          {conversations.map((c) => {
            const m = memberById(c.member_id);
            return (
              <li key={c.id} className={c.id === activeId ? "on" : ""}>
                <a href={`#/ask/${c.id}`} onClick={onPick} aria-current={c.id === activeId ? "page" : undefined}>
                  {m ? <Avatar member={m} size={22} /> : <FamilyGlyph size={22} />}
                  <span className="conv-title">{c.title || "New conversation"}</span>
                  <span className="conv-date">{whenShort(c.updated_at)}</span>
                </a>
                <IconButton icon="trash" label="Delete this conversation" size={15} className="conv-delete" onClick={() => onDelete(c)} />
              </li>
            );
          })}
        </ul>
      )}
    </nav>
  );
}

// ---------------------------------------------------------------- one exchange

function AnswerView({
  a,
  streaming,
  memberId,
  onRetry,
  onAskInstead,
  onChoose,
  onSendNow,
}: {
  a: LiveAnswer;
  streaming: boolean;
  memberId: string | null;
  onRetry?: () => void;
  /** Ask the same question again about the person it was sent about (keep_member). */
  onAskInstead?: () => void;
  onChoose?: (id: string) => void;
  /** Stop waiting for the attached page and ask now. */
  onSendNow?: () => void;
}) {
  const ctx = useChipContext(a.sources);
  const { memberById, refreshMembers, members } = useApp();
  const m = a.member ?? memberById(memberId) ?? null;
  const immediate = a.emergency?.level === "emergency";
  const showWorking = !immediate && streaming && !a.text && !a.error;
  // Haven answered about someone other than the person asked about (brain: the first
  // context's member, and an "Answering about …" status).
  const asked = a.askedFor === undefined ? undefined : memberById(a.askedFor);
  const switched =
    a.switchNote ?? (a.askedFor !== undefined && a.member && a.member.id !== a.askedFor ? `Answering about ${firstName(a.member.name)}` : null);
  const backTo = a.askedFor === undefined ? null : asked ? (asked.relation?.toLowerCase() === "me" ? "you" : firstName(asked.name)) : "the whole family";
  return (
    <div className="turn-answer">
      {a.emergency ? <EmergencyCard e={a.emergency} /> : null}
      {a.secondLook?.verdict === "recheck" ? <SecondLookMark look={a.secondLook} /> : null}
      {switched ? (
        <p className="turn-switched" role="status">
          <Icon name="person" size={15} />
          <span>{switched.replace(/\.$/, "")}.</span>
          {onAskInstead && backTo && !streaming ? (
            <button type="button" className="link-quiet" onClick={onAskInstead}>
              Ask about {backTo} instead
            </button>
          ) : null}
        </p>
      ) : null}
      {showWorking ? (
        <div className="turn-waiting">
          <Working>{a.status ?? "Reading the records…"}</Working>
          {a.waitingFor && onSendNow ? (
            <Button size="sm" variant="quiet" onClick={onSendNow}>
              Send now without it
            </Button>
          ) : null}
        </div>
      ) : null}
      {a.text ? (
        <div className={`answer${streaming ? " is-streaming" : ""}`}>
          <AnswerBody md={a.text} ctx={ctx} streaming={streaming} quietRecords={!!a.emergency} />
        </div>
      ) : null}
      {/* Statuses keep coming after the first words (L12): a quiet line under what is shown. */}
      {!immediate && streaming && a.text && a.status ? (
        <div className="turn-status">
          <Working key={a.status.replace(/\d+%/, "")}>{a.status}</Working>
        </div>
      ) : null}
      {!a.emergency && a.done && !a.error && <ComparisonVisit ctx={ctx} memberId={a.member?.id ?? a.answeredFor ?? null} />}
      {!immediate && a.summary ? <AnswerCardView card={a.summary} visitFor={a.member?.id ?? a.answeredFor ?? null} /> : null}
      {a.secondLook?.verdict === "ok" ? <SecondLookMark look={a.secondLook} /> : null}
      {a.stopped ? <p className="soft small turn-stopped">Stopped. Ask again whenever you like.</p> : null}
      {a.error && a.errorCode === "locked" && m ? (
        // The unlock prompt itself, under any emergency card that came first.
        <div className="turn-locked">
          <UnlockCard member={m} onUnlocked={() => void refreshMembers()} />
        </div>
      ) : a.error && a.errorCode === "choose_profile" && onChoose && !streaming ? (
        <Notice icon="person">
          <p>{a.error}</p>
          <div className="turn-profile">
            <select aria-label="Profile for this question" value={memberId ?? ""} onChange={e => onChoose(e.target.value)}>
              <option value="" disabled>Choose a person</option>
              {members.map(person => <option key={person.id} value={person.id}>{person.name}</option>)}
            </select>
            <Button variant="primary" size="sm" disabled={!memberId || !onAskInstead}
              onClick={onAskInstead}>Use this profile</Button>
          </div>
        </Notice>
      ) : a.error ? (
        <Notice
          tone="calm"
          icon={a.errorCode === "locked" ? "lock" : "info"}
          action={
            a.errorCode === "locked" && m ? (
              <Button size="sm" variant="quiet" icon="lock" onClick={() => navigate(`/family/${m.id}`)}>Unlock</Button>
            ) : onRetry ? (
              <Button size="sm" variant="quiet" icon="refresh" onClick={onRetry}>Try again</Button>
            ) : undefined
          }
        >
          {a.errorCode === "locked" && a.emergency ? `${a.error} The steps above do not need it.` : a.error}
        </Notice>
      ) : null}
      {a.done && !streaming && !a.error && !a.stopped && a.text ? (
        <AnswerSources ctx={ctx} model={a.model} look={a.secondLook} />
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- empty state

const SUGGEST_ICON: { [k: string]: IconName } = {
  general: "ask",
  result: "flask",
  medicine: "medicines",
  visit: "visits",
};

function ChartSuggestions({ memberId }: { memberId: string | null }) {
  const labs = useResource(s => memberId ? api.labs(memberId, "lab", s) : Promise.resolve([]), [memberId]);
  const choices = (labs.data ?? []).filter(s => s.points.length > 1 && s.points.every(p => p.record_id))
    .sort((a, b) => b.points.length - a.points.length).slice(0, 4);
  return <div className="ask-empty">
    <h2>{choices.length ? "Explore your results" : "What would you like to look up?"}</h2>
    <a className="trend-link" href={href("/today", { member: memberId })}><Icon name="book" size={16} /> Quick lookup · Browse health topics without saving a chat</a>
    <p className="soft">{!memberId ? "Choose someone above to compare their tests." :
      "See the numbers and the range on each date. Each reading opens its source."}</p>
    {memberId && <ul className="suggestions">
      {choices.map(s => <li key={s.key}>
        <button type="button" onClick={() => askHaven(memberId, COMPARE_READINGS, s.points.slice(-8).map(p => p.record_id!))}>
          <Icon name="health" size={17} /> <span>{s.title} · {s.points.length > 8 ? "Last 8" : s.points.length} readings</span>
        </button>
      </li>)}
    </ul>}
    <a className="trend-link" href={href("/health", { member: memberId, kind: "history" })}>Choose readings in Health <Icon name="arrowRight" size={16} /></a>
  </div>;
}

function EmptyAsk({ memberId, onAsk }: { memberId: string | null; onAsk: (q: string) => void }) {
  const { memberById } = useApp();
  const m = memberById(memberId);
  const sug = useResource<Suggestion[]>((s) => api.suggestions(memberId, s), [memberId]);
  const fallback: Suggestion[] = [
    { text: "What do my latest results mean?", kind: "result" },
    { text: "What should I ask at my next check-up?", kind: "general" },
    { text: "Is this cough something to worry about?", kind: "general" },
  ];
  const list = sug.data?.length ? sug.data : fallback;
  const who = m ? (m.relation?.toLowerCase() === "me" ? "you" : firstName(m.name)) : "your family";
  return (
    <div className="ask-empty">
      <h2>What would you like to understand?</h2>
      <p className="soft">
        Ask a health question for {who}, even without records. When records help, you can open the sources behind the answer.
      </p>
      <ul className="suggestions">
        {list.slice(0, 4).map((s, i) => (
          <li key={i}>
            <button
              type="button"
              onClick={() => (s.kind === "visit" && /^prepare/i.test(s.text) ? navigate("/visits", { member: s.member_id ?? memberId }) : onAsk(s.text))}
            >
              <Icon name={SUGGEST_ICON[s.kind] ?? "ask"} size={17} />
              <span>{s.text}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------------------------------------------------------------- composer

function Composer({
  streaming,
  onSend,
  onStop,
  attachments,
  onRemove,
  onFiles,
  busy,
  initial,
}: {
  streaming: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  attachments: ChatAttachment[];
  onRemove: (key: string) => void;
  onFiles?: (files: File[]) => void;
  busy: boolean;
  initial: string;
}) {
  const [text, setText] = useState(initial);
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => setText(initial), [initial]);
  useEffect(() => {
    const on = () => ref.current?.focus();
    window.addEventListener(FOCUS_ASK_EVENT, on);
    return () => window.removeEventListener(FOCUS_ASK_EVENT, on);
  }, []);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(220, el.scrollHeight) + "px";
  }, [text]);

  const send = () => {
    const t = text.trim();
    if (!t || streaming || busy) return;
    onSend(t);
    setText("");
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };

  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      <AttachmentChips items={attachments} onRemove={onRemove} />
      <div className="composer-row">
        {onFiles && <AttachButton onFiles={onFiles} />}
        <label htmlFor="composer" className="sr-only">
          Your question
        </label>
        <textarea
          id="composer"
          ref={ref}
          rows={1}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKey}
          onPaste={(e) => {
            const files = pastedFiles(e);
            if (files.length) {
              e.preventDefault();
              onFiles?.(files);
            }
          }}
          placeholder={streaming ? "Haven is answering…" : "Ask a question, or describe what's going on…"}
        />
        {streaming ? (
          <button type="button" className="send-btn is-stop" aria-label="Stop" onClick={onStop}>
            <Icon name="stop" size={16} strokeWidth={2.2} />
          </button>
        ) : (
          <button type="submit" className="send-btn" aria-label="Ask" disabled={!text.trim() || busy}>
            <Icon name="send" size={18} strokeWidth={2} />
          </button>
        )}
      </div>
    </form>
  );
}

// ---------------------------------------------------------------- the screen

export function Ask({ route }: { route: Route }) {
  const { members, focusId, memberById, status, download, toast, settings } = useApp();
  const convId = route.path[1] ?? null;
  const q = route.question?.text ?? route.query.get("q") ?? "";
  // Only an action in this window can send. A pasted link may prefill a draft.
  const autoSend = route.question?.send === true;
  const [memberId, setMemberId] = useState<string | null>(route.query.get("member") ?? focusId);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const att = useChatAttachments(memberById(memberId));
  const [dragging, setDragging] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  const convs = useResource<Conversation[]>(() => api.conversations(), []);
  const ctrl = useRef<AbortController | null>(null);
  const ownConv = useRef<string | null>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const pinned = useRef(false);
  const skipWait = useRef(false); // "Send now": stop waiting for an attached page // an emergency card stays in view for the rest of the answer
  const sendingRef = useRef(false); // a question is being sent
  const sentAuto = useRef(false);

  // Load a saved conversation (unless it is the one we are streaming into).
  useEffect(() => {
    if (convId && ownConv.current === convId) return;
    // StrictMode can repeat an initial effect while a new chat is being created.
    if (!convId && sendingRef.current && !ownConv.current) return;
    ownConv.current = null;
    ctrl.current?.abort();
    ctrl.current = null;
    sendingRef.current = false;
    setTurns([]);
    setStreaming(false);
    setLoadError(null);
    setLoading(!!convId);
    if (!convId) return;
    const request = new AbortController();
    api
      .conversation(convId, request.signal)
      .then((d) => {
        if (request.signal.aborted) return;
        setTurns(fromSaved(d.messages));
        // Files added with earlier questions: show their chips again ("Added … to …'s records").
        d.messages.forEach((m) => {
          if (m.role !== "user" || !m.import_ids?.length) return;
          void Promise.all(m.import_ids.map((iid) => api.import(iid).catch(() => null))).then((imps) => {
            if (request.signal.aborted) return;
            const chips: ChatAttachment[] = imps
              .filter((x): x is NonNullable<typeof x> => !!x)
              .map((imp) => ({
                key: imp.id,
                kind: "record",
                name: imp.label ?? "a file",
                url: null,
                file_id: null,
                import_id: imp.id,
                state: "ready" as const,
                member: whoseRecords(memberById(imp.member_id)),
                ...chipFromImport(imp),
              }));
            setTurns((ts) => ts.map((t) => (t.key === m.id ? { ...t, user: { ...t.user, attachments: [...t.user.attachments, ...chips] } } : t)));
          });
        });
        // Open at the start of the latest exchange, not the bottom of a long answer.
        stick.current = false;
        requestAnimationFrame(() => {
          const turns = threadRef.current?.querySelectorAll(".turn");
          const last = turns?.[turns.length - 1] as HTMLElement | undefined;
          if (threadRef.current && last) threadRef.current.scrollTop = Math.max(0, last.offsetTop - 16);
        });
        if (d.conversation.member_id !== undefined) setMemberId(d.conversation.member_id ?? null);
      })
      .catch((e) => { if (!request.signal.aborted) setLoadError(errorWords(toApiError(e))); })
      .finally(() => { if (!request.signal.aborted) setLoading(false); });
    return () => request.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [convId]);

  // Follow the answer as it streams, unless the reader scrolled up.
  useEffect(() => {
    const el = threadRef.current;
    if (!el || !stick.current) return;
    if (turns.at(-1)?.answer.sources.some(s => s.reading?.calculated)) {
      // A complete calculation arrives at once. Keep the date controls in view.
      const last = el.querySelector<HTMLElement>(".turn:last-child");
      if (last) el.scrollTop = Math.max(0, last.offsetTop - 16);
    } else {
      el.scrollTop = el.scrollHeight;
    }
  }, [turns]);

  const patchLast = useCallback((f: (a: LiveAnswer) => LiveAnswer) => {
    setTurns((ts) => {
      if (!ts.length) return ts;
      const next = ts.slice();
      const last = next[next.length - 1]!;
      next[next.length - 1] = { ...last, answer: f(last.answer) };
      return next;
    });
  }, []);

  const send = useCallback(
    async (content: string, given?: ChatAttachment[], keepMember?: boolean, labIds?: string[]) => {
      if (sendingRef.current) return;
      const list = (given ?? att.items).filter((a) => a.state === "ready").map(a =>
        a.draft ? { ...a, member: whoseRecords(memberById(memberId)) } : a);
      const files = list.filter((a) => a.kind === "image" && (a.file_id || a.draft));
      const records = list.filter((a) => a.kind === "record" && (a.import_id || a.draft));
      const patchAttachment = (key: string, patch: Partial<ChatAttachment>) => {
        setTurns((ts) => ts.map((turn, i) => i !== ts.length - 1 ? turn : {
          ...turn, user: { ...turn.user, attachments: turn.user.attachments.map((item) =>
            item.key === key ? { ...item, ...patch } : item) },
        }));
      };
      att.clear();
      stick.current = true;
      pinned.current = false;
      setTurns((ts) => [...ts, { key: `t${Date.now()}`, user: { content, attachments: list, labIds }, answer: { ...blank(), askedFor: memberId } }]);
      setStreaming(true);
      sendingRef.current = true;
      const ac = new AbortController();
      ctrl.current = ac;
      try {
        // An attached scan can take minutes. Check the words immediately
        // and let the full answer stream run without that wait on any alert.
        skipWait.current = false;
        if (records.length || files.some(f => f.draft)) {
          const screen = await api.screenBeforeWait({ content, member_id: memberId, keep_member: keepMember }, ac.signal);
          if (ctrl.current !== ac || ac.signal.aborted) return;
          const alert = screen.emergency;
          if (alert) {
            skipWait.current = true;
            patchLast((a) => ({ ...a, emergency: worse(a.emergency, alert) }));
            stick.current = false;
            pinned.current = true;
          }
          if (screen.confirm_profile) {
            patchLast(a => ({ ...a, done: true, errorCode: "choose_profile",
              error: "Check whose records to use before saving this attachment." }));
            return;
          }
        }
        if (ac.signal.aborted) return;
        let id = convId;
        if (!id) {
          // A locked profile cannot own a new conversation yet, but the words must still reach
          // the emergency check: start it unassigned and name the person on the message.
          const c = await api.createConversation({ member_id: memberId }).catch((e) => {
            if (toApiError(e).code === "locked" && memberId) return api.createConversation({ member_id: null });
            throw e;
          });
          if (ctrl.current !== ac || ac.signal.aborted) return;
          id = c.id;
          ownConv.current = id;
          navigate(`/ask/${id}`, undefined, true);
        } else {
          ownConv.current = id;
        }
        // Files added with the question are read into the records first, so the answer can use them.
        // Hold the question while the attached page is read, so the answer can be about it;
        // say how long, and let the person send now instead (QA: 70 s of "Reading…").
        const importIds: string[] = [];
        for (const r of records) {
          if (ctrl.current !== ac || ac.signal.aborted) return;
          let importId = r.import_id;
          if (!importId && r.draft) {
            patchLast((a) => ({ ...a, status: `Adding ${r.name} to ${r.member} records…` }));
            const imports = await api.importFiles([r.draft], memberId, ac.signal);
            if (ctrl.current !== ac || ac.signal.aborted) return;
            if (!imports.length) throw new ApiError(400, "import", "This file could not be added.");
            window.dispatchEvent(new Event("haven:imports-added"));
            importId = imports[0]!.id;
            patchAttachment(r.key, { import_id: importId, draft: undefined, ...chipFromImport(imports[0]!) });
          }
          if (!importId) continue;
          importIds.push(importId);
          if (skipWait.current) continue;
          const started = Date.now();
          let last: Import | null = null;
          while (!ac.signal.aborted && !skipWait.current && Date.now() - started < 180_000) {
            const imp = await api.import(importId).catch(() => null);
            if (ctrl.current !== ac) return;
            last = imp ?? last;
            if (!imp || !["queued", "reading"].includes(imp.status)) break;
            const eta = /about [^.…]+/i.exec(imp.message ?? "")?.[0];
            patchLast((a) => ({ ...a, waitingFor: r.name, status: `Reading ${r.name} carefully before answering, ${eta ?? "usually about a minute"}.` }));
            await new Promise((res) => setTimeout(res, 1000));
          }
          if (ctrl.current !== ac) return;
          patchLast((a) => ({ ...a, waitingFor: null, status: null }));
          // The chip in the conversation says where the file really is now.
          if (last) patchAttachment(r.key, chipFromImport(last));
        }
        const attachments: string[] = [];
        for (const file of files) {
          if (ctrl.current !== ac || ac.signal.aborted) return;
          if (file.file_id) attachments.push(file.file_id);
          else if (file.draft) {
            const uploaded = await api.upload(file.draft, ac.signal);
            if (ctrl.current !== ac || ac.signal.aborted) return;
            attachments.push(uploaded.file_id);
            patchAttachment(file.key, { file_id: uploaded.file_id, draft: undefined, url: fileUrl(uploaded.file_id) });
          }
        }
        for await (const ev of api.ask(id, { content, attachments, member_id: memberId, import_ids: importIds, ...(labIds?.length ? { lab_ids: labIds } : {}), ...(keepMember ? { keep_member: true } : {}) }, ac.signal)) {
          if (ctrl.current !== ac) return;
          switch (ev.event) {
            case "emergency": {
              // It can come twice: the instant rule check, then the model's check before any
              // words (D101). One card, the newest, except that it never steps down from
              // "emergency" to "urgent".
              const next = ev.data;
              patchLast((a) => ({ ...a, emergency: worse(a.emergency, next) }));
              // Keep the emergency card in view: stop following the answer below it.
              stick.current = false;
              pinned.current = true;
              requestAnimationFrame(() => {
                const turns = threadRef.current?.querySelectorAll(".turn");
                const last = turns?.[turns.length - 1] as HTMLElement | undefined;
                if (threadRef.current && last) threadRef.current.scrollTop = Math.max(0, last.offsetTop - 16);
              });
              break;
            }
            case "context":
              // It can come several times (L12): the person first, then the sources, then again
              // before a token that cites a record not named yet. The latest list replaces the last.
              patchLast((a) => ({ ...a, sources: ev.data.sources ?? a.sources, member: ev.data.member ?? a.member }));
              break;
            case "status":
              // "Answering about Rosa" is a note above the answer, not a working line.
              if (/^Answering about /.test(ev.data.text)) patchLast((a) => ({ ...a, switchNote: ev.data.text }));
              else patchLast((a) => ({ ...a, status: ev.data.text }));
              break;
            case "token":
              patchLast((a) => ({ ...a, text: a.text + ev.data.text }));
              break;
            case "summary":
              patchLast((a) => ({ ...a, summary: ev.data }));
              break;
            case "second_look":
              patchLast((a) => ({ ...a, secondLook: ev.data, checking: false }));
              break;
            case "done":
              patchLast((a) => ({ ...a, model: ev.data.model, done: true, checking: false }));
              break;
            case "error":
              patchLast((a) => ({
                ...a, error: ev.data.message, errorCode: ev.data.code ?? null, done: true, checking: false,
                ...(["incomplete", "locked"].includes(ev.data.code ?? "") ? { text: "", sources: [], summary: null, secondLook: null } : {}),
              }));
              break;
          }
        }
        if (ctrl.current === ac) convs.reload();
      } catch (e) {
        if (ctrl.current === ac && !ac.signal.aborted) {
          patchLast((a) => a.done ? a : ({
            ...a, text: "", sources: [], summary: null, secondLook: null,
            error: errorWords(toApiError(e)), done: true, checking: false,
          }));
        }
      } finally {
        if (ctrl.current === ac) {
          if (ac.signal.aborted) patchLast((a) => ({ ...a, stopped: !a.done, done: true, checking: false }));
          setStreaming(false);
          sendingRef.current = false;
          ctrl.current = null;
          pinned.current = false;
        }
      }
    },
    [att, convId, memberId, memberById, patchLast, convs],
  );

  // Arriving from Today with a question: ask it at once.
  useEffect(() => {
    const handed = route.question?.attachments ?? [];
    if (autoSend && q && !sentAuto.current && !convId) {
      sentAuto.current = true;
      navigate("/ask", { member: memberId }, true);
      void send(q, handed, false, route.question?.labIds);
    } else if (handed.length) {
      att.setItems(handed);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoSend, q]);

  // Stop the answer when leaving the screen (but not on StrictMode's test remount in dev).
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      setTimeout(() => {
        if (!mounted.current) ctrl.current?.abort();
      }, 0);
    };
  }, []);

  const onFiles = att.add;

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    const files = Array.from(e.dataTransfer.files ?? []);
    if (files.length) void onFiles(files);
  };

  // "Ask again" re-sends the question with the same attached pages and photos (QA: it
  // dropped them, and the answer then ignored the page).
  const lastTurn = [...turns].reverse().find((t) => t.user.content);
  const lastUser = lastTurn?.user.content;
  const askAgain = () => lastTurn && void send(lastTurn.user.content, lastTurn.user.attachments, false, lastTurn.user.labIds);
  // Delete with Undo: hidden at once, deleted when the toast goes (QA).
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const deleteConv = (c: Conversation) => {
    setHidden((h) => new Set(h).add(c.id));
    if (c.id === convId) navigate("/ask");
    const t = setTimeout(() => {
      void api.deleteConversation(c.id).catch(() => {}).then(() => convs.reload());
    }, 7000);
    toast("Conversation deleted", {
      label: "Undo",
      run: () => {
        clearTimeout(t);
        setHidden((h) => {
          const n = new Set(h);
          n.delete(c.id);
          return n;
        });
      },
    });
  };

  // A new conversation starts clean even if the last answer's stream is still finishing (its
  // second look, say): stop it and clear the thread. A draft in the box stays. (QA)
  const newConversation = () => {
    ctrl.current?.abort();
    ctrl.current = null;
    sendingRef.current = false;
    ownConv.current = null;
    setStreaming(false);
    setTurns([]);
    navigate("/ask", memberId ? { member: memberId } : undefined);
  };

  const notReady = !status.ready;
  const [narrow, setNarrow] = useState(() => window.matchMedia("(max-width: 1180px)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 1180px)");
    const on = () => setNarrow(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);

  return (
    <div
      className={`ask${listOpen ? " list-open" : ""}`}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setDragging(true);
        }
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragging(false);
      }}
      onDrop={onDrop}
    >
      {/* Off-canvas below 1180 px: out of the tab order until opened (QA). */}
      <aside className="ask-side" inert={narrow && !listOpen ? true : undefined}>
        <ConversationList conversations={convs.data?.filter((c) => !hidden.has(c.id))} activeId={convId} onDelete={deleteConv} onPick={() => setListOpen(false)} onNew={newConversation} />
      </aside>
      {listOpen ? <div className="ask-side-scrim" onClick={() => setListOpen(false)} /> : null}

      <section className="ask-main" aria-label="Conversation">
        <header className="ask-head">
          <IconButton icon="records" label={listOpen ? "Hide conversations" : "Show conversations"} className="ask-list-toggle" onClick={() => setListOpen((o) => !o)} />
          <h1 className="sr-only">Ask Haven</h1>
          <WhoSwitcher members={members} value={memberId} onChange={setMemberId} allowFamily />
          <div className="ask-head-actions">
            {turns.length ? (
              // Only when the list (with its "New conversation" button) is tucked away.
              <Button size="sm" variant="quiet" icon="plus" className="ask-new-narrow" onClick={newConversation}>
                New
              </Button>
            ) : null}
          </div>
        </header>

        <div
          className="ask-thread"
          ref={threadRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            if (!pinned.current) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
          }}
          aria-live="polite"
          aria-busy={streaming}
        >
          <div className="ask-thread-inner">
            {loading ? <Working>Opening the conversation…</Working> : null}
            {loadError ? <Notice>{loadError}</Notice> : null}
            {!loading && !loadError && turns.length === 0 && (notReady
              ? <ChartSuggestions memberId={memberId} />
              : <EmptyAsk memberId={memberId} onAsk={(t) => void send(t)} />)}
            {turns.map((t, i) => {
              const isLast = i === turns.length - 1;
              return (
                <article key={t.key} className="turn">
                  {t.user.content ? (
                    <div className="turn-user">
                      {t.user.attachments.length ? (
                        <div className="turn-user-files">
                          {t.user.attachments.map((a) =>
                            a.kind === "image" && (a.url || a.draft) ? (
                              <AttachmentImage key={a.key} item={a} alt={a.name} />
                            ) : (
                              <span key={a.key} className="attach-chip is-ready is-record">
                                <Icon name="checkCircle" size={15} />
                                {attachmentWords(a)}
                              </span>
                            ),
                          )}
                        </div>
                      ) : null}
                      <p>{t.user.content}</p>
                    </div>
                  ) : null}
                  <AnswerView
                    a={t.answer}
                    streaming={isLast && streaming}
                    memberId={memberId}
                    onRetry={isLast && !streaming && lastUser ? askAgain : undefined}
                    onChoose={isLast ? setMemberId : undefined}
                    onAskInstead={isLast && !streaming && t.user.content ? () => {
                      if (t.answer.errorCode === "choose_profile") setTurns(ts => ts.slice(0, -1));
                      void send(t.user.content, t.user.attachments, true, t.user.labIds);
                    } : undefined}
                    onSendNow={isLast && streaming ? () => (skipWait.current = true) : undefined}
                  />
                  {isLast && !streaming && t.answer.done && !t.answer.error && lastUser && !t.answer.sources.some(s => s.reading?.calculated) ? (
                    <div className="turn-actions">
                      <Button size="sm" variant="quiet" icon="refresh" onClick={askAgain}>
                        Ask again
                      </Button>
                    </div>
                  ) : null}
                </article>
              );
            })}
          </div>
        </div>

        <div className="ask-bottom">
          {notReady && !status.sample ? (
            <div className="ask-ready-note">
              {download
                ? <GettingReady what="answers" compact />
                : <p>Try “Show my glucose history” or <a href="#/settings/advanced">set up a model</a> for other questions.</p>}
            </div>
          ) : null}
          {(!status.sample || !notReady) && <Composer
            streaming={streaming}
            onSend={(t) => void send(t)}
            onStop={() => ctrl.current?.abort()}
            attachments={att.items}
            onRemove={att.remove}
            onFiles={status.sample ? undefined : (f) => void onFiles(f)}
            busy={att.busy || loading || !!loadError}
            initial={autoSend ? "" : q}
          />}
          <p className="ask-foot">
            {footerLine(settings?.emergency_number)}
          </p>
        </div>

        {dragging ? (
          <div className="drop-overlay" aria-hidden="true">
            <Icon name="photo" size={28} />
            <p>Drop to attach to your question</p>
          </div>
        ) : null}
      </section>
    </div>
  );
}
