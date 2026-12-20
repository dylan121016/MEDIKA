// Family: everyone, then one person's overview. Adding and editing people, and the
// optional soft passcode per profile (L5).

import { useEffect, useRef, useState, type ReactNode } from "react";
import { avatarFile, useLocalPhoto } from "../lib/localPhoto";
import { ApiError, api, fileUrl } from "../api/client";
import type { HealthRecord, Member, MemberCreate, Overview, Sex } from "../api/types";
import { useApp } from "../app/state";
import { Avatar } from "../components/Avatar";
import { RangeBar } from "../components/Charts";
import { Icon, KIND_ICON } from "../components/Icon";
import { Button, Dialog, EmptyState, ErrorNote, Field, Loading, Notice, PageHeader, Select, TextArea, TextInput } from "../components/ui";
import { ageLabel, relationLabel, relativeDayInline, doseLine, firstName, isDiscuss, isLockedNow, isoDate, longDate, plural, possessive, recordValue, shortDate } from "../lib/format";
import { dedupeMedicines, foldSameAs, mergeAllergies } from "../lib/merge";
import { SameAsNote } from "../components/SameAs";
import { errorWords, passcodeError, toApiError, useCountdown, useResource } from "../lib/hooks";
import { href, navigate, type Route } from "../lib/router";
import { hasShell, resetPasscode } from "../lib/shell";
import { labTitle, medName } from "../lib/labels";
import { clearPrivateViews } from "../lib/privacy";
import { profileOpened } from "../lib/profileSession";

const RELATIONS = ["伴侣", "女儿", "儿子", "母亲", "父亲", "祖母", "祖父", "姐妹", "兄弟", "朋友"];

// ---------------------------------------------------------------- add / edit

export function MemberForm({
  member,
  first,
  onSaved,
  onCancel,
  submitLabel,
}: {
  member?: Member;
  first?: boolean;
  onSaved: (m: Member) => void | Promise<void>;
  onCancel?: () => void;
  submitLabel?: string;
}) {
  const isMe = first || member?.relation?.toLowerCase() === "me";
  const known = member?.relation && (RELATIONS.includes(member.relation) || isMe);
  const [name, setName] = useState(member?.name ?? "");
  const [birth, setBirth] = useState(member?.birth_date ?? "");
  const [relation, setRelation] = useState(isMe ? "Me" : known ? member!.relation! : member?.relation ? "其他" : "");
  const [otherRel, setOtherRel] = useState(known ? "" : member?.relation ?? "");
  const [sex, setSex] = useState<Sex | "">(member?.sex ?? "");
  const [notes, setNotes] = useState(member?.notes ?? "");
  const [photo, setPhoto] = useState<string | null>(member?.photo_file_id ?? null);
  const [draft, setDraft] = useState<File>();
  const preview = useLocalPhoto(draft);
  const photoUrl = draft ? preview : photo ? fileUrl(photo) : null;
  const processing = useRef<AbortController | null>(null);
  useEffect(() => () => processing.current?.abort(), []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);

  const save = async () => {
    if (!name.trim()) {
      setNameError("填写姓名，名字或昵称即可。");
      return;
    }
    setBusy(true);
    setError(null);
    const body: MemberCreate = {
      name: name.trim(),
      birth_date: birth || null,
      relation: relation === "其他" ? otherRel.trim() || null : relation || null,
      sex: sex || null,
      notes: notes.trim() || null,
      photo_file_id: photo,
    };
    try {
      if (draft) {
        const task = new AbortController();
        processing.current = task;
        const uploaded = await api.upload(draft, task.signal);
        if (task.signal.aborted) return;
        body.photo_file_id = uploaded.file_id;
        setPhoto(uploaded.file_id);
        setDraft(undefined);
      }
      const m = member ? await api.updateMember(member.id, body) : await api.createMember(body);
      await onSaved(m);
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };

  const pickPhoto = async (f: File | undefined) => {
    if (!f) return;
    if (!f.type.startsWith("image/") && !/\.(jpe?g|png|gif|webp|heic|heif)$/i.test(f.name)) {
      setError(`${f.name} 不是照片。请选择 JPEG 或 PNG 图片。`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setDraft(await avatarFile(f));
    } catch {
      setError("无法添加该照片，请使用 JPEG 或 PNG。");
    } finally {
      setBusy(false);
    }
  };

  return (
    <form
      className="member-form"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div className="member-form-photo">
        <label className="photo-pick" title="添加照片（可选）">
          {photoUrl ? <img src={photoUrl} alt="" /> : <Icon name="photo" size={22} />}
          <input type="file" accept="image/*" disabled={busy} className="sr-only" onChange={(e) => {
            void pickPhoto(e.target.files?.[0]);
            e.target.value = "";
          }} />
          <span className="sr-only">添加照片（可选）</span>
        </label>
        {photoUrl ? <button type="button" className="link-quiet small" disabled={busy}
          onClick={() => { setDraft(undefined); setPhoto(null); }}>移除照片</button>
          : <span className="soft small">照片（选填）</span>}
      </div>
      <div className="member-form-fields">
        <Field label={isMe ? "你的姓名" : "姓名"} error={nameError}>
          {(id, d) => (
            <TextInput
              id={id}
              aria-describedby={d}
              value={name}
              autoFocus
              autoComplete={isMe ? "name" : "off"}
              onChange={(e) => {
                setName(e.target.value);
                setNameError(null);
              }}
              placeholder={isMe ? "Maya" : "他们的姓名或你对他们的称呼"}
              data-autofocus
            />
          )}
        </Field>
        <div className="form-row">
          <Field label="生日" hint="可选">
            {(id, d) => <TextInput id={id} aria-describedby={d} type="date" value={birth} max={isoDate(new Date())} onChange={(e) => setBirth(e.target.value)} />}
          </Field>
          {!isMe ? (
            <Field label="它们是你的">
              {(id) => (
                <Select id={id} value={relation} onChange={(e) => setRelation(e.target.value)}>
                  <option value="">选择…</option>
                  {RELATIONS.map((r) => (
                    <option key={r} value={r}>
                      {r.toLowerCase()}
                    </option>
                  ))}
                  <option value="其他">其他人</option>
                </Select>
              )}
            </Field>
          ) : (
            <Field label="Sex" hint="可选。某些通常范围取决于它。">
              {(id, d) => (
                <Select id={id} aria-describedby={d} value={sex} onChange={(e) => setSex(e.target.value as Sex | "")}>
                  <option value="">不便透露</option>
                  <option value="female">女</option>
                  <option value="male">男</option>
                  <option value="other">其他</option>
                </Select>
              )}
            </Field>
          )}
        </div>
        {relation === "其他" ? (
          <Field label="他们与你的关系是？">
            {(id) => <TextInput id={id} value={otherRel} onChange={(e) => setOtherRel(e.target.value)} placeholder="姑姑、照护者、邻居……" />}
          </Field>
        ) : null}
        {!isMe ? (
          <Field label="Sex" hint="可选。某些通常范围取决于它。">
            {(id, d) => (
              <Select id={id} aria-describedby={d} value={sex} onChange={(e) => setSex(e.target.value as Sex | "")}>
                <option value="">不便透露</option>
                <option value="female">女</option>
                <option value="male">男</option>
                <option value="other">其他</option>
              </Select>
            )}
          </Field>
        ) : null}
        {member ? (
          <Field label="需要 MEDIKA 留意的事项" hint="例如：听力不佳、偏好上午预约。">
            {(id, d) => <TextArea id={id} aria-describedby={d} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />}
          </Field>
        ) : null}
        {error ? <Notice>{error}</Notice> : null}
        <div className="form-actions">
          {onCancel ? (
            <Button variant="quiet" onClick={onCancel}>
              取消
            </Button>
          ) : null}
          <Button type="submit" variant="primary" busy={busy}>
            {submitLabel ?? (member ? "保存" : "添加")}
          </Button>
        </div>
      </div>
    </form>
  );
}

export function MemberDialog({
  open,
  onClose,
  onSaved,
  member,
  first,
}: {
  open: boolean;
  onClose: () => void;
  onSaved: (m: Member) => void | Promise<void>;
  member?: Member;
  first?: boolean;
}) {
  return (
    <Dialog open={open} onClose={onClose} title={member ? `Edit ${firstName(member.name)}` : first ? "添加自己" : "添加成员"} width={560}>
      <MemberForm member={member} first={first} onSaved={onSaved} onCancel={onClose} />
    </Dialog>
  );
}

// ---------------------------------------------------------------- passcode

function PasscodeDialog({ member, open, onClose, onChanged }: { member: Member; open: boolean; onClose: () => void; onChanged: () => void }) {
  const has = !!member.locked;
  const [mode, setMode] = useState<"set" | "change" | "remove">(has ? "change" : "set");
  const [current, setCurrent] = useState("");
  const [code, setCode] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [wait, startWait] = useCountdown();
  useEffect(() => {
    if (open) {
      setMode(has ? "change" : "set");
      setCurrent("");
      setCode("");
      setAgain("");
      setError(null);
    }
  }, [open, has]);

  const submit = async () => {
    setError(null);
    if (mode !== "remove" && code.length < 4) return setError("Use at least 4 characters.");
    if (mode !== "remove" && code !== again) return setError("两次输入的密码不一致。");
    setBusy(true);
    try {
      if (mode === "remove") await api.removeLock(member.id, { passcode: current });
      else await api.setLock(member.id, { passcode: code, current: has ? current : null });
      if (mode === "remove") onChanged();
      else clearPrivateViews();
      onClose();
    } catch (e) {
      setError(passcodeError(toApiError(e), "这不是当前的密码。", startWait));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={has ? `${possessive(firstName(member.name))} passcode` : `添加密码 for ${firstName(member.name)}`}
      description={
        <p>
          密码会隐藏此档案以及使用过它的对话，包括 MEDIKA 无法判断涉及哪些人的较早对话。所有记录共用一个加密保险库。任何能通过 Mac 用户身份验证的人都可以重置密码。
        </p>
      }
      footer={
        <>
          {has ? (
            <Button variant="quiet" onClick={() => setMode(mode === "remove" ? "change" : "remove")}>
              {mode === "remove" ? "改为其他" : "移除密码"}
            </Button>
          ) : null}
          <span className="grow" />
          <Button variant="quiet" onClick={onClose}>
            取消
          </Button>
          <Button type="submit" form={`passcode-${member.id}`} variant={mode === "remove" ? "danger" : "primary"} busy={busy} disabled={wait > 0}>
            {wait > 0 ? `Wait ${wait}s` : mode === "remove" ? "移除密码" : has ? "修改密码" : "添加密码"}
          </Button>
        </>
      }
    >
      <form
        id={`passcode-${member.id}`}
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        {has ? <Field label="当前密码">{(id) => <TextInput id={id} type="password" value={current} onChange={(e) => setCurrent(e.target.value)} data-autofocus />}</Field> : null}
        {mode !== "remove" ? (
          <>
            <Field label={has ? "新密码" : "密码"} hint="至少 4 个字符。">
              {(id, d) => <TextInput id={id} aria-describedby={d} type="password" value={code} onChange={(e) => setCode(e.target.value)} data-autofocus={!has || undefined} />}
            </Field>
            <Field label="再次输入">{(id) => <TextInput id={id} type="password" value={again} onChange={(e) => setAgain(e.target.value)} />}</Field>
          </>
        ) : null}
        {wait > 0 ? (
          <p className="field-hint field-hint-error" role="alert">
            Too many tries. You can try again in {wait} {wait === 1 ? "second" : "seconds"}.
          </p>
        ) : error && !/too many tries/i.test(error) ? (
          <p className="field-hint field-hint-error" role="alert">{error}</p>
        ) : null}
      </form>
    </Dialog>
  );
}

export function UnlockCard({ member, onUnlocked }: { member: Member; onUnlocked: () => void }) {
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { settings } = useApp();
  const interval = settings?.profile_lock_minutes ?? 5;
  const [forgot, setForgot] = useState(false);
  const [wait, startWait] = useCountdown();
  const unlock = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.unlock(member.id, code);
      profileOpened();
      onUnlocked();
    } catch (e) {
      setError(passcodeError(toApiError(e), "密码不正确，请重试。", startWait));
    } finally {
      setBusy(false);
    }
  };
  const reset = async () => {
    const ok = await resetPasscode(member.id, `remove the passcode on ${possessive(firstName(member.name))} profile`);
    if (!ok) setError("MEDIKA 无法确认操作者是你本人，因此密码未重置。");
    else onUnlocked();
  };
  return (
    <div className="unlock">
      <Avatar member={member} size={64} />
      <h2>{possessive(firstName(member.name))}的档案已锁定</h2>
      <p className="soft">输入密码以打开此档案。在 MEDIKA 中闲置 {plural(interval, "minute")} 后或当你退出时，它会自动锁定。</p>
      <form
        className="unlock-form"
        onSubmit={(e) => {
          e.preventDefault();
          void unlock();
        }}
      >
        <label htmlFor="unlock-code" className="sr-only">
          密码
        </label>
        <TextInput id="unlock-code" type="password" value={code} onChange={(e) => setCode(e.target.value)} placeholder="密码" autoFocus />
        <Button type="submit" variant="primary" busy={busy} disabled={!code || wait > 0}>
          {wait > 0 ? `Wait ${wait}s` : "解锁"}
        </Button>
      </form>
      {wait > 0 ? (
        <p className="field-hint field-hint-error" role="alert">
          Too many tries. You can try again in {wait} {wait === 1 ? "second" : "seconds"}.
        </p>
      ) : error && !/too many tries/i.test(error) ? (
        <p className="field-hint field-hint-error" role="alert">{error}</p>
      ) : null}
      <button type="button" className="link-quiet" onClick={() => setForgot((f) => !f)}>
        忘记密码了？
      </button>
      {forgot ? (
        <p className="soft small unlock-forgot">
          {hasShell() ? (
            <>
              You can reset it with Touch ID or your Mac password.{" "}
              <Button size="sm" variant="quiet" onClick={reset}>
                使用 Touch ID 重置
              </Button>
            </>
          ) : (
            "重置忘记的密码需要使用 MEDIKA Mac 应用，在该应用中可用 Touch ID 或 Mac 密码确认你的身份。在此浏览器窗口中无法使用。"
          )}
        </p>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- the family

function PersonCard({ m }: { m: Member }) {
  const lockedNow = isLockedNow(m);
  const ov = useResource<Overview | null>((s) => (lockedNow ? Promise.resolve(null) : api.overview(m.id, s)), [m.id, lockedNow]);
  const o = ov.data;
  // Latest result of each kind only (recent_labs is newest first).
  const latest = new Map<string, HealthRecord>();
  for (const r of o?.recent_labs ?? []) if (!latest.has(r.title)) latest.set(r.title, r);
  const flagged = [...latest.values()].filter((r) => isDiscuss(r.flag)).length;
  return (
    <a className="person-card" href={`#/family/${m.id}`}>
      <Avatar member={m} size={64} />
      <span className="person-card-name">{m.name}</span>
      <span className="soft small">{[relationLabel(m.relation), ageLabel(m.birth_date)].filter(Boolean).join(", ")}</span>
      <span className="person-card-facts">
        {lockedNow ? (
          <span className="soft small">
            <Icon name="lock" size={13} /> Locked
          </span>
        ) : o ? (
          <>
            <span>{plural(dedupeMedicines(foldSameAs(o.medications).shown).length, "medicine")}</span>
            <span>{plural(foldSameAs(o.conditions).shown.length, "condition")}</span>
            {flagged ? <span className="is-discuss">{plural(flagged, "result")}待讨论</span> : null}
          </>
        ) : (
          <span className="soft small">&nbsp;</span>
        )}
      </span>
    </a>
  );
}

/** The "Bring back" toast per person, so deleting them for good can take it away. */
const bringBack = new Map<string, number>();

/** Remove someone: off the family list (records kept, can be brought back), or for good. */
function RemoveDialog({ open, onClose, id, name }: { open: boolean; onClose: () => void; id: string; name: string }) {
  const { refreshMembers, toast } = useApp();
  const [purge, setPurge] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open) {
      setPurge(false);
      setError(null);
    }
  }, [open]);
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      if (purge) await api.purgeMember(id);
      else await api.deleteMember(id);
      await refreshMembers();
      onClose();
      navigate("/family");
      if (purge) toast(`${name} 及其全部记录已从这台 Mac 删除。`);
      else
        bringBack.set(
          id,
          toast(`已将${name}从家人列表中移除。其记录仍会保留。`, {
            label: "恢复",
            run: () => void api.restoreMember(id).then(() => refreshMembers(), () => toast(`MEDIKA 无法恢复${name}。`)),
          }),
        );
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`移除 ${name}?`}
      footer={
        <>
          <Button variant="quiet" onClick={onClose}>
            Keep {name}
          </Button>
          <Button variant="danger" busy={busy} onClick={go}>
            {purge ? "永久删除" : "从列表中移除"}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p>
          {name} 将不再显示在 MEDIKA 中。其记录仍保留在这台 Mac 上，你可以随时从"家人"页面恢复 {name}。
        </p>
        <label className="check-row">
          <input type="checkbox" checked={purge} onChange={(e) => setPurge(e.target.checked)} />
          <span>
            Permanently delete {possessive(name)} records, documents, visits and chats, including shared chats that used this profile and older
            whole-family chats. You can only recover them from a previous backup.
          </span>
        </label>
        {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : null}
      </div>
    </Dialog>
  );
}

/** People taken off the list: bring them back, or delete them for good. */
function RemovedPeople() {
  const { refreshMembers, toast, dismissToast } = useApp();
  const list = useResource<Member[]>(() => api.archivedMembers(), []);
  const [purging, setPurging] = useState<Member | null>(null);
  const [unlocking, setUnlocking] = useState<Member | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!list.data?.length) return null;
  return (
    <section className="removed-people" aria-label="已从列表中移除">
      <h2 className="group-title">已从列表中移除</h2>
      <ul>
        {list.data.map((m) => (
          <li key={m.id}>
            <Avatar member={m} size={32} />
            <span className="removed-name">{m.name}</span>
            {isLockedNow(m) ? (
              <Button size="sm" variant="quiet" icon="lock" onClick={() => setUnlocking(m)}>解锁</Button>
            ) : <>
            <Button
              size="sm"
              variant="quiet"
              onClick={async () => {
                try {
                  await api.restoreMember(m.id);
                  await refreshMembers();
                  list.reload();
                  toast(`${firstName(m.name)} is back on the family list`);
                } catch (e) {
                  setError(errorWords(toApiError(e)));
                }
              }}
            >
              恢复
            </Button>
            <Button size="sm" variant="quiet" icon="trash" onClick={() => setPurging(m)}>
              永久删除
            </Button>
            </>}
          </li>
        ))}
      </ul>
      {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : null}
      <Dialog open={!!unlocking} onClose={() => setUnlocking(null)} title="解锁已移除的个人资料">
        {unlocking ? <UnlockCard member={unlocking} onUnlocked={() => { setUnlocking(null); list.reload(); }} /> : null}
      </Dialog>
      <Dialog
        open={!!purging}
        onClose={() => setPurging(null)}
        title={`删除 ${purging?.name ?? ""} for good?`}
        footer={
          <>
            <Button variant="quiet" onClick={() => setPurging(null)}>取消</Button>
            <Button
              variant="danger"
              onClick={async () => {
                const m = purging!;
                try {
                  await api.purgeMember(m.id);
                  const t = bringBack.get(m.id);
                  if (t !== undefined) dismissToast(t);
                  bringBack.delete(m.id);
                  setPurging(null);
                  list.reload();
                  toast(`${m.name} 及其全部记录已从这台 Mac 删除。`);
                } catch (e) {
                  setPurging(null);
                  setError(errorWords(toApiError(e)));
                }
              }}
            >
              永久删除
            </Button>
          </>
        }
      >
        <p>这会永久删除他们的记录、文档、就诊记录和对话，包括使用此档案的共享对话以及较早的全家对话。只能从之前的备份中恢复。</p>
      </Dialog>
    </section>
  );
}

function FamilyList() {
  const { members, membersLoaded, refreshMembers } = useApp();
  const [adding, setAdding] = useState(false);
  if (!membersLoaded) return <Loading>正在打开你的家庭…</Loading>;
  return (
    <div className="page">
      <PageHeader
        title="家人"
        actions={
          // The "Add someone" card in the grid does this once there is a family.
          members.length === 0 ? (
            <Button variant="primary" icon="plus" onClick={() => setAdding(true)}>
              添加成员
            </Button>
          ) : undefined
        }
      >
        为你关心的每个人建立一份档案。打开即可查看其疾病、药物、过敏和疫苗情况。
      </PageHeader>
      {members.length === 0 ? (
        <EmptyState icon="family" title="从你开始" action={<Button variant="primary" onClick={() => setAdding(true)}>添加自己</Button>}>
          <p>然后添加你协助照看健康的人。</p>
        </EmptyState>
      ) : (
        <div className="person-grid">
          {members.map((m) => (
            <PersonCard key={m.id} m={m} />
          ))}
          <button type="button" className="person-card person-add" onClick={() => setAdding(true)}>
            <span className="avatar avatar-add-circle" style={{ width: 64, height: 64 }}>
              <Icon name="plus" size={24} />
            </span>
            <span className="person-card-name">添加成员</span>
            <span className="soft small">伴侣、子女、父母或你关心的任何人</span>
          </button>
        </div>
      )}
      <RemovedPeople />
      <MemberDialog
        open={adding}
        first={members.length === 0}
        onClose={() => setAdding(false)}
        onSaved={async (m) => {
          await refreshMembers();
          setAdding(false);
          navigate(`/family/${m.id}`);
        }}
      />
    </div>
  );
}

// ---------------------------------------------------------------- one person

function Block({ title, icon, count, children, empty, link }: { title: string; icon: keyof typeof KIND_ICON | string; count?: number; children: ReactNode; empty?: string; link?: { href: string; label: string } }) {
  return (
    <section className="ov-block">
      <header>
        <h2>
          <span className="ov-block-icon" aria-hidden="true">
            <Icon name={(KIND_ICON[icon] ?? icon) as never} size={16} />
          </span>
          {title}
          {count ? <span className="ov-count num">{count}</span> : null}
        </h2>
        {link ? (
          <a className="link-quiet" href={link.href}>
            {link.label}
          </a>
        ) : null}
      </header>
      {empty ? <p className="soft">{empty}</p> : children}
    </section>
  );
}

/** "10 mg, once a day": the strength from the name unless the dose already says it, then how often. */
function medSub(r: HealthRecord): string | undefined {
  const strength = medName(r.title).strength;
  const dose = doseLine(r.detail);
  const norm = (x: string) => x.toLowerCase().replace(/\s+/g, "");
  const parts = [strength && !(dose && norm(dose).includes(norm(strength))) ? strength : null, dose || null].filter(Boolean);
  return parts.length ? parts.join(", ") : undefined;
}

function RecordLine({ r, sub, same, onChanged }: { r: HealthRecord; sub?: string; same?: HealthRecord; onChanged?: () => void }) {
  const { openPanel } = useApp();
  return (
    <li>
      <button type="button" className="ov-line" onClick={() => openPanel({ kind: "record", id: r.id, label: r.title })}>
        <span className="ov-line-title">{labTitle(r)}</span>
        <span className="soft small">{sub ?? r.summary ?? (r.occurred_at ? `Since ${shortDate(r.occurred_at)}` : "")}</span>
      </button>
      {same ? <SameAsNote keep={r} other={same} onDone={() => onChanged?.()} /> : null}
    </li>
  );
}

function Person({ id }: { id: string }) {
  const { memberById, refreshMembers, toast } = useApp();
  const member = memberById(id);
  const ov = useResource<Overview>((s) => api.overview(id, s), [id, member?.unlocked]);
  const [editing, setEditing] = useState(false);
  const [passcode, setPasscode] = useState(false);
  const [removing, setRemoving] = useState(false);

  if (!member) {
    return (
      <div className="page">
        <EmptyState icon="family" title="此人不在 MEDIKA 中" action={<Button onClick={() => navigate("/family")}>返回家人</Button>} />
      </div>
    );
  }
  const name = firstName(member.name);
  const isMe = member.relation?.toLowerCase() === "me";
  const locked = isLockedNow(member) || (ov.error instanceof ApiError && ov.error.code === "locked");

  return (
    <div className="page person">
      <a className="back-link" href="#/family">
        <Icon name="chevronLeft" size={16} />
        家人
      </a>
      <header className="person-head">
        <Avatar member={member} size={76} />
        <div className="person-head-text">
          <h1>{member.name}</h1>
          <p className="soft">
            {[relationLabel(member.relation), ageLabel(member.birth_date) ? `${ageLabel(member.birth_date)}${/\d$/.test(ageLabel(member.birth_date)) ? " years old" : " old"}` : null, member.blood_type && !isLockedNow(member) ? `血型 ${member.blood_type}` : null]
              .filter(Boolean)
              .join(", ")}
            {member.locked ? (
              <span className="person-lock">
                <Icon name="lock" size={13} /> Passcode on
              </span>
            ) : null}
          </p>
        </div>
        <div className="person-actions" hidden={isLockedNow(member)}>
          <Button variant="primary" icon="ask" onClick={() => navigate("/ask", { member: id })}>
            Ask about {isMe ? "you" : name}
          </Button>
          <Button icon="plus" onClick={() => navigate("/add", { member: id })}>
            添加记录
          </Button>
          <Button variant="quiet" icon="pencil" onClick={() => setEditing(true)}>
            编辑
          </Button>
        </div>
      </header>

      {locked ? (
        <UnlockCard
          member={member}
          onUnlocked={async () => {
            await refreshMembers();
            ov.reload();
          }}
        />
      ) : ov.loading && !ov.data ? (
        <Loading>Opening {possessive(name)} records…</Loading>
      ) : ov.error ? (
        <ErrorNote message={errorWords(ov.error)} onRetry={ov.reload} />
      ) : ov.data ? (
        <PersonBody o={ov.data} onChanged={ov.reload} />
      ) : null}

      <div className="person-foot" hidden={isLockedNow(member)}>
        {member.locked && member.unlocked ? (
          <Button
            variant="quiet"
            size="sm"
            icon="lock"
            onClick={async () => {
              try {
                await api.relock(member.id);
                clearPrivateViews();
              } catch (e) {
                toast(errorWords(toApiError(e)));
              }
            }}
          >
            Lock now
          </Button>
        ) : null}
        <Button variant="quiet" size="sm" icon="lock" onClick={() => setPasscode(true)}>
          {member.locked ? "密码" : "添加密码"}
        </Button>
        <Button
          variant="quiet"
          size="sm"
          icon="download"
          onClick={async () => {
            try {
              const { blob, name: file } = await api.exportFhir(id);
              const url = URL.createObjectURL(blob);
              const a = document.createElement("a");
              a.href = url;
              a.download = file;
              a.click();
              setTimeout(() => URL.revokeObjectURL(url), 5000);
              toast(`${possessive(name)} 记录 saved, ready for another app or a new doctor`);
            } catch (e) {
              toast(errorWords(toApiError(e)));
            }
          }}
        >
          导出{name}的记录
        </Button>
        {!isMe ? (
          <Button variant="quiet" size="sm" icon="trash" onClick={() => setRemoving(true)}>
            从 MEDIKA 移除 {name}
          </Button>
        ) : null}
      </div>

      <MemberDialog
        open={editing}
        member={member}
        onClose={() => setEditing(false)}
        onSaved={async () => {
          await refreshMembers();
          setEditing(false);
          toast("已保存");
        }}
      />
      <PasscodeDialog member={member} open={passcode} onClose={() => setPasscode(false)} onChanged={() => void refreshMembers()} />
      <RemoveDialog open={removing} onClose={() => setRemoving(false)} id={id} name={name} />
    </div>
  );
}

function PersonBody({ o, onChanged }: { o: Overview; onChanged: () => void }) {
  const { openPanel } = useApp();
  // A record that may duplicate another shows as one line with a "Same?" question (importers).
  const conditions = foldSameAs(o.conditions);
  const meds = foldSameAs(o.medications);
  const id = o.member.id;
  const vitals = Object.values(o.vitals);
  const labsByTitle = new Map<string, HealthRecord>();
  for (const r of o.recent_labs) if (!labsByTitle.has(r.title)) labsByTitle.set(r.title, r);
  const total = Object.values(o.counts).reduce((s, n) => s + n, 0);
  return (
    <div className="person-body">
      {o.allergies.length ? (
        <section className="allergy-band" aria-label="过敏">
          <Icon name="allergy" size={18} />
          <span className="allergy-band-title">过敏</span>
          <ul>
            {mergeAllergies(o.allergies).map((a) => (
              <li key={a.id}>
                <button type="button" onClick={() => openPanel({ kind: "record", id: a.id, label: a.title })}>
                  <strong>{a.title}</strong>
                  {a.detail.reaction ? <span>{`: ${String(a.detail.reaction).toLowerCase()}`}</span> : null}
                  {String(a.detail.severity ?? "").toLowerCase() === "severe" ? <span className="tag tag-discuss">重度</span> : null}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        <p className="soft small no-allergy">未记录过敏原。</p>
      )}

      <div className="ov-grid">
        <Block title="病症" icon="condition" count={conditions.shown.length} empty={o.conditions.length ? undefined : "暂无记录。"}>
          <ul className="ov-lines">
            {conditions.shown.map((r) => (
              <RecordLine key={r.id} r={r} sub={r.occurred_at ? `Since ${longDate(r.occurred_at)}` : undefined} same={conditions.candidates.get(r.id)} onChanged={onChanged} />
            ))}
          </ul>
        </Block>
        <Block title="药品" icon="medication" count={dedupeMedicines(meds.shown).length} empty={o.medications.length ? undefined : "暂无记录。"} link={{ href: href("/medicines", { member: id }), label: "详情" }}>
          <ul className="ov-lines">
            {dedupeMedicines(meds.shown).map((r) => (
              <RecordLine key={r.id} r={{ ...r, title: medName(r.title).name }} sub={medSub(r)} same={meds.candidates.get(r.id)} onChanged={onChanged} />
            ))}
          </ul>
        </Block>
        <Block title="近期结果" icon="lab" empty={labsByTitle.size ? undefined : "暂无结果。"} link={{ href: href("/health", { member: id }), label: "全部结果" }}>
          <ul className="ov-results">
            {[...labsByTitle.values()].slice(0, 6).map((r) => (
              <li key={r.id}>
                <button type="button" onClick={() => openPanel({ kind: "record", id: r.id, label: r.title })}>
                  <span className="ov-line-title">{labTitle(r)}</span>
                  <span className={`num${isDiscuss(r.flag) ? " is-discuss" : ""}`}>{recordValue(r)}</span>
                  {r.value_num != null && (r.ref_low != null || r.ref_high != null) ? <RangeBar value={r.value_num} low={r.ref_low} high={r.ref_high} flag={r.flag} unit={r.unit} /> : <span />}
                </button>
              </li>
            ))}
          </ul>
        </Block>
        <Block title="测量" icon="vital" empty={vitals.length || o.member.height_cm || o.member.weight_kg ? undefined : "暂无记录。导入 Apple 健康数据即可填充。"} link={vitals.length ? { href: href("/health", { member: id, kind: "vital" }), label: "趋势" } : undefined}>
          <dl className="measure-grid">
            {vitals.slice(0, 6).map((v) => (
              <div key={v.id}>
                <dt>{labTitle(v).replace(/ \((systolic|diastolic)\)/, "")}</dt>
                <dd className="num">
                  {recordValue(v)}
                  <span className="soft small"> {shortDate(v.occurred_at)}</span>
                </dd>
              </div>
            ))}
          </dl>
        </Block>
        <Block title="疫苗" icon="immunization" count={o.immunizations.length} empty={o.immunizations.length ? undefined : "暂无记录。"}>
          <ul className="ov-lines">
            {o.immunizations.slice(0, 5).map((r) => (
              <RecordLine key={r.id} r={r} sub={longDate(r.occurred_at)} />
            ))}
          </ul>
        </Block>
        <Block title="下次就诊" icon="visits" empty={o.upcoming_visit ? undefined : "暂无预约。"} link={{ href: href("/visits", { member: id }), label: "就诊" }}>
          {o.upcoming_visit ? (
            <a className="ov-visit" href={`#/visits/${o.upcoming_visit.id}`}>
              <strong>{o.upcoming_visit.title}</strong>
              <span className="soft small">
                {[o.upcoming_visit.clinician, longDate(o.upcoming_visit.visit_date, { omitThisYear: true }), relativeDayInline(o.upcoming_visit.visit_date)].filter(Boolean).join(", ")}
              </span>
            </a>
          ) : null}
        </Block>
      </div>

      {o.member.notes ? (
        <section className="ov-notes">
          <h2>需牢记</h2>
          <p>{o.member.notes}</p>
        </section>
      ) : null}

      <a className="ov-all" href={href("/records", { member: id })}>
        <Icon name="records" size={16} />
        {total ? `查看${possessive(firstName(o.member.name))}时间线上的全部${plural(total, "record")}` : `查看${possessive(firstName(o.member.name))}的时间线`}
        <Icon name="chevronRight" size={16} />
      </a>
    </div>
  );
}

export function Family({ route }: { route: Route }) {
  const id = route.path[1];
  return id ? <Person id={id} /> : <FamilyList />;
}
