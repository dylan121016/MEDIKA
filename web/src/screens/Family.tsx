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

const RELATIONS = ["Partner", "Daughter", "Son", "Mother", "Father", "Grandmother", "Grandfather", "Sister", "Brother", "Friend"];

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
  const [relation, setRelation] = useState(isMe ? "Me" : known ? member!.relation! : member?.relation ? "Other" : "");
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
      setNameError("Add a name, even just a first name or a nickname.");
      return;
    }
    setBusy(true);
    setError(null);
    const body: MemberCreate = {
      name: name.trim(),
      birth_date: birth || null,
      relation: relation === "Other" ? otherRel.trim() || null : relation || null,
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
      setError(`${f.name} is not a photo. Choose a JPEG or PNG.`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setDraft(await avatarFile(f));
    } catch {
      setError("That photo could not be added. Try a JPEG or PNG.");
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
        <label className="photo-pick" title="Add a photo (optional)">
          {photoUrl ? <img src={photoUrl} alt="" /> : <Icon name="photo" size={22} />}
          <input type="file" accept="image/*" disabled={busy} className="sr-only" onChange={(e) => {
            void pickPhoto(e.target.files?.[0]);
            e.target.value = "";
          }} />
          <span className="sr-only">Add a photo (optional)</span>
        </label>
        {photoUrl ? <button type="button" className="link-quiet small" disabled={busy}
          onClick={() => { setDraft(undefined); setPhoto(null); }}>Remove photo</button>
          : <span className="soft small">Photo, optional</span>}
      </div>
      <div className="member-form-fields">
        <Field label={isMe ? "Your name" : "Name"} error={nameError}>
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
              placeholder={isMe ? "Maya" : "Their name or what you call them"}
              data-autofocus
            />
          )}
        </Field>
        <div className="form-row">
          <Field label="Birthday" hint="Optional">
            {(id, d) => <TextInput id={id} aria-describedby={d} type="date" value={birth} max={isoDate(new Date())} onChange={(e) => setBirth(e.target.value)} />}
          </Field>
          {!isMe ? (
            <Field label="They are your">
              {(id) => (
                <Select id={id} value={relation} onChange={(e) => setRelation(e.target.value)}>
                  <option value="">Choose…</option>
                  {RELATIONS.map((r) => (
                    <option key={r} value={r}>
                      {r.toLowerCase()}
                    </option>
                  ))}
                  <option value="Other">someone else</option>
                </Select>
              )}
            </Field>
          ) : (
            <Field label="Sex" hint="Optional. Some usual ranges depend on it.">
              {(id, d) => (
                <Select id={id} aria-describedby={d} value={sex} onChange={(e) => setSex(e.target.value as Sex | "")}>
                  <option value="">Prefer not to say</option>
                  <option value="female">Female</option>
                  <option value="male">Male</option>
                  <option value="other">Other</option>
                </Select>
              )}
            </Field>
          )}
        </div>
        {relation === "Other" ? (
          <Field label="How are they related to you?">
            {(id) => <TextInput id={id} value={otherRel} onChange={(e) => setOtherRel(e.target.value)} placeholder="Aunt, carer, neighbour…" />}
          </Field>
        ) : null}
        {!isMe ? (
          <Field label="Sex" hint="Optional. Some usual ranges depend on it.">
            {(id, d) => (
              <Select id={id} aria-describedby={d} value={sex} onChange={(e) => setSex(e.target.value as Sex | "")}>
                <option value="">Prefer not to say</option>
                <option value="female">Female</option>
                <option value="male">Male</option>
                <option value="other">Other</option>
              </Select>
            )}
          </Field>
        ) : null}
        {member ? (
          <Field label="Anything Haven should keep in mind" hint="For example: hard of hearing, prefers morning appointments.">
            {(id, d) => <TextArea id={id} aria-describedby={d} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />}
          </Field>
        ) : null}
        {error ? <Notice>{error}</Notice> : null}
        <div className="form-actions">
          {onCancel ? (
            <Button variant="quiet" onClick={onCancel}>
              Cancel
            </Button>
          ) : null}
          <Button type="submit" variant="primary" busy={busy}>
            {submitLabel ?? (member ? "Save" : "Add")}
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
    <Dialog open={open} onClose={onClose} title={member ? `Edit ${firstName(member.name)}` : first ? "Add yourself" : "Add someone"} width={560}>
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
    if (mode !== "remove" && code !== again) return setError("The two passcodes do not match.");
    setBusy(true);
    try {
      if (mode === "remove") await api.removeLock(member.id, { passcode: current });
      else await api.setLock(member.id, { passcode: code, current: has ? current : null });
      if (mode === "remove") onChanged();
      else clearPrivateViews();
      onClose();
    } catch (e) {
      setError(passcodeError(toApiError(e), "That is not the current passcode.", startWait));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={has ? `${possessive(firstName(member.name))} passcode` : `Add a passcode for ${firstName(member.name)}`}
      description={
        <p>
          A passcode hides this profile and chats that used it, including older chats where Haven can’t tell who was included. Records share the same encrypted vault. Anyone who can authenticate as the Mac user can reset a passcode.
        </p>
      }
      footer={
        <>
          {has ? (
            <Button variant="quiet" onClick={() => setMode(mode === "remove" ? "change" : "remove")}>
              {mode === "remove" ? "Change it instead" : "Remove the passcode"}
            </Button>
          ) : null}
          <span className="grow" />
          <Button variant="quiet" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" form={`passcode-${member.id}`} variant={mode === "remove" ? "danger" : "primary"} busy={busy} disabled={wait > 0}>
            {wait > 0 ? `Wait ${wait}s` : mode === "remove" ? "Remove passcode" : has ? "Change passcode" : "Add passcode"}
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
        {has ? <Field label="Current passcode">{(id) => <TextInput id={id} type="password" value={current} onChange={(e) => setCurrent(e.target.value)} data-autofocus />}</Field> : null}
        {mode !== "remove" ? (
          <>
            <Field label={has ? "New passcode" : "Passcode"} hint="At least 4 characters.">
              {(id, d) => <TextInput id={id} aria-describedby={d} type="password" value={code} onChange={(e) => setCode(e.target.value)} data-autofocus={!has || undefined} />}
            </Field>
            <Field label="Type it again">{(id) => <TextInput id={id} type="password" value={again} onChange={(e) => setAgain(e.target.value)} />}</Field>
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
      setError(passcodeError(toApiError(e), "That passcode is not right. Try again.", startWait));
    } finally {
      setBusy(false);
    }
  };
  const reset = async () => {
    const ok = await resetPasscode(member.id, `remove the passcode on ${possessive(firstName(member.name))} profile`);
    if (!ok) setError("Haven could not confirm it is you, so the passcode was not reset.");
    else onUnlocked();
  };
  return (
    <div className="unlock">
      <Avatar member={member} size={64} />
      <h2>{possessive(firstName(member.name))} profile is locked</h2>
      <p className="soft">Enter the passcode to open this profile. It locks after {plural(interval, "minute")} of inactivity in Haven or when you quit.</p>
      <form
        className="unlock-form"
        onSubmit={(e) => {
          e.preventDefault();
          void unlock();
        }}
      >
        <label htmlFor="unlock-code" className="sr-only">
          Passcode
        </label>
        <TextInput id="unlock-code" type="password" value={code} onChange={(e) => setCode(e.target.value)} placeholder="Passcode" autoFocus />
        <Button type="submit" variant="primary" busy={busy} disabled={!code || wait > 0}>
          {wait > 0 ? `Wait ${wait}s` : "Unlock"}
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
        Forgot the passcode?
      </button>
      {forgot ? (
        <p className="soft small unlock-forgot">
          {hasShell() ? (
            <>
              You can reset it with Touch ID or your Mac password.{" "}
              <Button size="sm" variant="quiet" onClick={reset}>
                Reset with Touch ID
              </Button>
            </>
          ) : (
            "Resetting a forgotten passcode needs the Haven Mac app, where Touch ID or your Mac password can confirm it is you. In this browser window it is not available."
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
            {flagged ? <span className="is-discuss">{plural(flagged, "result")} to discuss</span> : null}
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
      if (purge) toast(`${name} and everything of theirs was deleted from this Mac.`);
      else
        bringBack.set(
          id,
          toast(`${name} was taken off the family list. Their records are kept.`, {
            label: "Bring back",
            run: () => void api.restoreMember(id).then(() => refreshMembers(), () => toast(`Haven could not bring ${name} back.`)),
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
      title={`Remove ${name}?`}
      footer={
        <>
          <Button variant="quiet" onClick={onClose}>
            Keep {name}
          </Button>
          <Button variant="danger" busy={busy} onClick={go}>
            {purge ? "Delete for good" : "Remove from the list"}
          </Button>
        </>
      }
    >
      <div className="stack">
        <p>
          {name} will no longer appear in Haven. Their records stay on this Mac, and you can bring {name} back from Family at any time.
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
    <section className="removed-people" aria-label="Removed from the list">
      <h2 className="group-title">Removed from the list</h2>
      <ul>
        {list.data.map((m) => (
          <li key={m.id}>
            <Avatar member={m} size={32} />
            <span className="removed-name">{m.name}</span>
            {isLockedNow(m) ? (
              <Button size="sm" variant="quiet" icon="lock" onClick={() => setUnlocking(m)}>Unlock</Button>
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
              Bring back
            </Button>
            <Button size="sm" variant="quiet" icon="trash" onClick={() => setPurging(m)}>
              Delete for good
            </Button>
            </>}
          </li>
        ))}
      </ul>
      {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : null}
      <Dialog open={!!unlocking} onClose={() => setUnlocking(null)} title="Unlock a removed profile">
        {unlocking ? <UnlockCard member={unlocking} onUnlocked={() => { setUnlocking(null); list.reload(); }} /> : null}
      </Dialog>
      <Dialog
        open={!!purging}
        onClose={() => setPurging(null)}
        title={`Delete ${purging?.name ?? ""} for good?`}
        footer={
          <>
            <Button variant="quiet" onClick={() => setPurging(null)}>Cancel</Button>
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
                  toast(`${m.name} and everything of theirs was deleted from this Mac.`);
                } catch (e) {
                  setPurging(null);
                  setError(errorWords(toApiError(e)));
                }
              }}
            >
              Delete for good
            </Button>
          </>
        }
      >
        <p>This permanently deletes their records, documents, visits and chats, including shared chats that used this profile and older whole-family chats. You can only recover them from a previous backup.</p>
      </Dialog>
    </section>
  );
}

function FamilyList() {
  const { members, membersLoaded, refreshMembers } = useApp();
  const [adding, setAdding] = useState(false);
  if (!membersLoaded) return <Loading>Opening your family…</Loading>;
  return (
    <div className="page">
      <PageHeader
        title="Family"
        actions={
          // The "Add someone" card in the grid does this once there is a family.
          members.length === 0 ? (
            <Button variant="primary" icon="plus" onClick={() => setAdding(true)}>
              Add someone
            </Button>
          ) : undefined
        }
      >
        A profile for everyone you care for. Open one to see their conditions, medicines, allergies and vaccines.
      </PageHeader>
      {members.length === 0 ? (
        <EmptyState icon="family" title="Start with you" action={<Button variant="primary" onClick={() => setAdding(true)}>Add yourself</Button>}>
          <p>Then add the people whose health you help look after.</p>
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
            <span className="person-card-name">Add someone</span>
            <span className="soft small">A partner, child, parent or anyone you care for</span>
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
        <EmptyState icon="family" title="This person is not in Haven" action={<Button onClick={() => navigate("/family")}>Back to family</Button>} />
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
        Family
      </a>
      <header className="person-head">
        <Avatar member={member} size={76} />
        <div className="person-head-text">
          <h1>{member.name}</h1>
          <p className="soft">
            {[relationLabel(member.relation), ageLabel(member.birth_date) ? `${ageLabel(member.birth_date)}${/\d$/.test(ageLabel(member.birth_date)) ? " years old" : " old"}` : null, member.blood_type && !isLockedNow(member) ? `Blood type ${member.blood_type}` : null]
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
            Add a record
          </Button>
          <Button variant="quiet" icon="pencil" onClick={() => setEditing(true)}>
            Edit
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
          {member.locked ? "Passcode" : "Add a passcode"}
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
              toast(`${possessive(name)} records saved, ready for another app or a new doctor`);
            } catch (e) {
              toast(errorWords(toApiError(e)));
            }
          }}
        >
          Export {possessive(name)} records
        </Button>
        {!isMe ? (
          <Button variant="quiet" size="sm" icon="trash" onClick={() => setRemoving(true)}>
            Remove {name} from Haven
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
          toast("Saved");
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
        <section className="allergy-band" aria-label="Allergies">
          <Icon name="allergy" size={18} />
          <span className="allergy-band-title">Allergies</span>
          <ul>
            {mergeAllergies(o.allergies).map((a) => (
              <li key={a.id}>
                <button type="button" onClick={() => openPanel({ kind: "record", id: a.id, label: a.title })}>
                  <strong>{a.title}</strong>
                  {a.detail.reaction ? <span>{`: ${String(a.detail.reaction).toLowerCase()}`}</span> : null}
                  {String(a.detail.severity ?? "").toLowerCase() === "severe" ? <span className="tag tag-discuss">Severe</span> : null}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        <p className="soft small no-allergy">No allergies recorded.</p>
      )}

      <div className="ov-grid">
        <Block title="Conditions" icon="condition" count={conditions.shown.length} empty={o.conditions.length ? undefined : "None recorded."}>
          <ul className="ov-lines">
            {conditions.shown.map((r) => (
              <RecordLine key={r.id} r={r} sub={r.occurred_at ? `Since ${longDate(r.occurred_at)}` : undefined} same={conditions.candidates.get(r.id)} onChanged={onChanged} />
            ))}
          </ul>
        </Block>
        <Block title="Medicines" icon="medication" count={dedupeMedicines(meds.shown).length} empty={o.medications.length ? undefined : "None recorded."} link={{ href: href("/medicines", { member: id }), label: "Details" }}>
          <ul className="ov-lines">
            {dedupeMedicines(meds.shown).map((r) => (
              <RecordLine key={r.id} r={{ ...r, title: medName(r.title).name }} sub={medSub(r)} same={meds.candidates.get(r.id)} onChanged={onChanged} />
            ))}
          </ul>
        </Block>
        <Block title="Recent results" icon="lab" empty={labsByTitle.size ? undefined : "No results yet."} link={{ href: href("/health", { member: id }), label: "All results" }}>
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
        <Block title="Measurements" icon="vital" empty={vitals.length || o.member.height_cm || o.member.weight_kg ? undefined : "None recorded yet. Apple Health exports fill this in."} link={vitals.length ? { href: href("/health", { member: id, kind: "vital" }), label: "Trends" } : undefined}>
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
        <Block title="Vaccines" icon="immunization" count={o.immunizations.length} empty={o.immunizations.length ? undefined : "None recorded."}>
          <ul className="ov-lines">
            {o.immunizations.slice(0, 5).map((r) => (
              <RecordLine key={r.id} r={r} sub={longDate(r.occurred_at)} />
            ))}
          </ul>
        </Block>
        <Block title="Next visit" icon="visits" empty={o.upcoming_visit ? undefined : "Nothing booked."} link={{ href: href("/visits", { member: id }), label: "Visits" }}>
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
          <h2>To keep in mind</h2>
          <p>{o.member.notes}</p>
        </section>
      ) : null}

      <a className="ov-all" href={href("/records", { member: id })}>
        <Icon name="records" size={16} />
        {total ? `See all ${plural(total, "record")} on ${possessive(firstName(o.member.name))} timeline` : `See ${possessive(firstName(o.member.name))} timeline`}
        <Icon name="chevronRight" size={16} />
      </a>
    </div>
  );
}

export function Family({ route }: { route: Route }) {
  const id = route.path[1];
  return id ? <Person id={id} /> : <FamilyList />;
}
