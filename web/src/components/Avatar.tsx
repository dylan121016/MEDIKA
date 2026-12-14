import { useEffect, useRef, useState } from "react";
import { fileUrl } from "../api/client";
import type { Member } from "../api/types";
import { firstName, initials, isLockedNow, relationLabel } from "../lib/format";
import { Icon } from "./Icon";

export function Avatar({ member, size = 40, ring }: { member: Pick<Member, "name" | "color" | "photo_file_id" | "locked" | "unlocked">; size?: number; ring?: boolean }) {
  const [broken, setBroken] = useState(false);
  const photo = member.photo_file_id && !isLockedNow(member) && !broken ? fileUrl(member.photo_file_id) : null;
  return (
    <span
      className={`avatar${ring ? " avatar-ring" : ""}`}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.4), background: `var(--avatar-${member.color}, var(--avatar-sage))` }}
      aria-hidden="true"
    >
      {photo ? <img src={photo} alt="" onError={() => setBroken(true)} /> : initials(member.name)}
      {isLockedNow(member) ? (
        <span className="avatar-lock">
          <Icon name="lock" size={Math.max(10, Math.round(size * 0.26))} strokeWidth={2} />
        </span>
      ) : null}
    </span>
  );
}

/** A family avatar for "the whole family": three small dots in household tints. */
export function FamilyGlyph({ size = 40 }: { size?: number }) {
  return (
    <span className="avatar avatar-family" style={{ width: size, height: size }} aria-hidden="true">
      <Icon name="family" size={Math.round(size * 0.5)} />
    </span>
  );
}

/** Today's row of family avatars: pick who this is about. */
export function AvatarRow({
  members,
  value,
  onChange,
  onAdd,
}: {
  members: Member[];
  value: string | null;
  onChange: (id: string) => void;
  onAdd?: () => void;
}) {
  return (
    <div
      className="avatar-row"
      role="radiogroup"
      aria-label="Who is this about"
      onKeyDown={(e) => {
        // Arrow keys move between people, as in any radio group.
        const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
        if (!step || !members.length) return;
        e.preventDefault();
        const row = e.currentTarget;
        const i = Math.max(0, members.findIndex((m) => m.id === value));
        const next = members[(i + step + members.length) % members.length]!;
        onChange(next.id);
        requestAnimationFrame(() => row.querySelector<HTMLElement>(`[data-id="${next.id}"]`)?.focus());
      }}
    >
      {members.map((m, idx) => {
        const on = m.id === value;
        const focusable = on || (!members.some((x) => x.id === value) && idx === 0);
        return (
          <button
            key={m.id}
            type="button"
            role="radio"
            data-id={m.id}
            aria-checked={on}
            tabIndex={focusable ? 0 : -1}
            className={`avatar-choice${on ? " on" : ""}`}
            onClick={() => onChange(m.id)}
          >
            <Avatar member={m} size={38} ring={on} />
            <span className="avatar-choice-name">{m.relation?.toLowerCase() === "me" ? "You" : firstName(m.name)}</span>
          </button>
        );
      })}
      {onAdd ? (
        <button type="button" className="avatar-choice avatar-add" onClick={onAdd}>
          <span className="avatar avatar-add-circle" style={{ width: 38, height: 38 }}>
            <Icon name="plus" size={20} />
          </span>
          <span className="avatar-choice-name">Add</span>
        </button>
      ) : null}
    </div>
  );
}

/** "About Maya ▾": a compact switcher with an optional whole-family choice. */
export function WhoSwitcher({
  members,
  value,
  onChange,
  allowFamily,
  prefix = "About",
}: {
  members: Member[];
  value: string | null;
  onChange: (id: string | null) => void;
  allowFamily?: boolean;
  prefix?: string;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const current = members.find((m) => m.id === value);

  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", off);
    window.addEventListener("keydown", esc);
    return () => {
      window.removeEventListener("mousedown", off);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);

  const shared = current && members.some(m => m.id !== current.id && firstName(m.name).toLowerCase() === firstName(current.name).toLowerCase());
  const name = current ? (shared ? current.name : firstName(current.name)) : "the whole family";
  const label = current?.relation?.toLowerCase() === "me" ? `${name} (you)` : name;

  return (
    <div className="who" ref={ref}>
      <button
        type="button"
        className="who-btn"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        {current ? <Avatar member={current} size={24} /> : <FamilyGlyph size={24} />}
        <span>
          <span className="who-prefix">{prefix} </span>
          {label}
        </span>
        <Icon name="chevronDown" size={14} />
      </button>
      {open ? (
        <ul className="who-menu" role="listbox" aria-label="Who is this about">
          {allowFamily ? (
            <li>
              <button
                type="button"
                role="option"
                aria-selected={value === null}
                onClick={() => {
                  onChange(null);
                  setOpen(false);
                }}
              >
                <FamilyGlyph size={28} />
                <span>The whole family</span>
                {value === null ? <Icon name="check" size={16} /> : null}
              </button>
            </li>
          ) : null}
          {members.map((m) => (
            <li key={m.id}>
              <button
                type="button"
                role="option"
                aria-selected={m.id === value}
                onClick={() => {
                  onChange(m.id);
                  setOpen(false);
                }}
              >
                <Avatar member={m} size={28} />
                <span>
                  {m.name}
                  {m.relation ? <span className="who-rel"> {relationLabel(m.relation)}</span> : null}
                </span>
                {m.id === value ? <Icon name="check" size={16} /> : null}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
