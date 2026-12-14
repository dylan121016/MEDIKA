// Small building blocks shared by every screen. Styling lives in styles/components.css.

import {
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ComponentProps,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";
import { createPortal } from "react-dom";
import { Icon, type IconName } from "./Icon";

type Variant = "primary" | "secondary" | "quiet" | "danger";

export function Button({
  variant = "secondary",
  icon,
  size = "md",
  busy,
  children,
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  icon?: IconName;
  size?: "sm" | "md" | "lg";
  busy?: boolean;
}) {
  return (
    <button
      type="button"
      className={`btn btn-${variant} btn-${size} ${className}`}
      aria-busy={busy || undefined}
      {...rest}
      disabled={rest.disabled || busy}
    >
      {icon ? <Icon name={icon} size={size === "sm" ? 16 : 18} /> : null}
      {children ? <span>{children}</span> : null}
    </button>
  );
}

export function IconButton({
  icon,
  label,
  size = 18,
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { icon: IconName; label: string; size?: number }) {
  return (
    <button type="button" className={`icon-btn ${className}`} aria-label={label} title={label} {...rest}>
      <Icon name={icon} size={size} />
    </button>
  );
}

export function Field({
  label,
  hint,
  error,
  children,
  id,
}: {
  label: string;
  hint?: ReactNode;
  error?: string | null;
  children: (id: string, describedBy: string | undefined) => ReactNode;
  id?: string;
}) {
  const auto = useId();
  const fid = id ?? auto;
  const hintId = hint || error ? `${fid}-hint` : undefined;
  return (
    <div className={`field${error ? " field-error" : ""}`}>
      <label htmlFor={fid}>{label}</label>
      {children(fid, hintId)}
      {error ? (
        <p className="field-hint field-hint-error" id={hintId} role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="field-hint" id={hintId}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function TextInput(props: ComponentProps<"input">) {
  return <input type="text" {...props} className={`input ${props.className ?? ""}`} />;
}

export function TextArea(props: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props} className={`input textarea ${props.className ?? ""}`} />;
}

export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <span className="select-wrap">
      <select {...props} className={`input select ${props.className ?? ""}`} />
      <Icon name="chevronDown" size={16} className="select-chevron" />
    </span>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  size = "md",
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
  size?: "sm" | "md";
}) {
  return (
    <div className={`segmented segmented-${size}`} role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={o.value === value}
          className={o.value === value ? "on" : ""}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({
  checked,
  onChange,
  label,
  id,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  id?: string;
  disabled?: boolean;
}) {
  return (
    <button
      id={id}
      type="button"
      disabled={disabled}
      role="switch"
      aria-checked={checked}
      aria-label={label}
      className={`switch${checked ? " on" : ""}`}
      onClick={() => onChange(!checked)}
    >
      <span />
    </button>
  );
}

/** A progress bar with words; never a bare spinner. */
export function Progress({ value, label, tone = "forest" }: { value: number; label: string; tone?: "forest" | "discuss" }) {
  const pct = Math.round(Math.min(1, Math.max(0, value)) * 100);
  return (
    <div
      className={`progress progress-${tone}`}
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={pct}
      aria-label={label}
    >
      <span style={{ width: `${pct}%` }} />
    </div>
  );
}

/** A quiet "working on it" line: a breathing dot and words. */
/** A line while Haven works. After a while it says how long it has been, so a slow first
 *  answer (the helper starting up) never looks stuck (QA: 48 s of "Thinking it through…").
 *  `progress` (0..1), when the server sends one, shows as a bar. */
export function Working({ children, progress }: { children: ReactNode; progress?: number | null }) {
  const [since] = useState(() => Date.now());
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);
  const secs = Math.round((Date.now() - since) / 1000);
  return (
    <div className="working-wrap">
      <p className="working" role="status">
        <span className="working-dot" aria-hidden="true" />
        {children}
        {secs >= 8 ? <span className="working-time">{secs < 60 ? ` ${secs} s` : ` ${Math.floor(secs / 60)} min ${secs % 60} s`}</span> : null}
      </p>
      {secs >= 15 ? <p className="working-note">The first answer after a pause takes longer while Haven's helper starts up.</p> : null}
      {progress != null ? <Progress value={progress} label="Progress" /> : null}
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  children,
  action,
}: {
  icon?: IconName;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      {icon ? (
        <span className="empty-icon" aria-hidden="true">
          <Icon name={icon} size={22} />
        </span>
      ) : null}
      <h3>{title}</h3>
      {children ? <div className="empty-body">{children}</div> : null}
      {action ? <div className="empty-action">{action}</div> : null}
    </div>
  );
}

export function Notice({
  tone = "calm",
  icon = "info",
  children,
  action,
}: {
  tone?: "calm" | "discuss" | "urgent";
  icon?: IconName;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className={`notice notice-${tone}`} role={tone === "calm" ? "status" : "alert"}>
      <Icon name={icon} size={18} />
      <div className="notice-body">{children}</div>
      {action ? <div className="notice-action">{action}</div> : null}
    </div>
  );
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Notice
      tone="calm"
      icon="info"
      action={onRetry ? <Button size="sm" variant="quiet" icon="refresh" onClick={onRetry}>Try again</Button> : undefined}
    >
      {message}
    </Notice>
  );
}

function useEscape(onClose: () => void, active = true) {
  useEffect(() => {
    if (!active) return;
    const on = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [onClose, active]);
}

/** Keep Tab inside a dialog or sheet, and give focus back where it came from. */
export function useFocusTrap(ref: React.RefObject<HTMLElement | null>, active: boolean) {
  useEffect(() => {
    if (!active) return;
    const before = document.activeElement as HTMLElement | null;
    const el = ref.current;
    const focusables = () =>
      Array.from(
        el?.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      ).filter((n) => n.offsetParent !== null);
    const first = el?.querySelector<HTMLElement>("[data-autofocus]") ?? focusables()[0];
    first?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || !el) return;
      const list = focusables();
      if (list.length === 0) return;
      const a = list[0]!;
      const z = list[list.length - 1]!;
      if (e.shiftKey && document.activeElement === a) {
        e.preventDefault();
        z.focus();
      } else if (!e.shiftKey && document.activeElement === z) {
        e.preventDefault();
        a.focus();
      }
    };
    el?.addEventListener("keydown", onKey);
    return () => {
      el?.removeEventListener("keydown", onKey);
      before?.focus?.();
    };
  }, [ref, active]);
}

export function Dialog({
  open,
  onClose,
  title,
  children,
  footer,
  width = 480,
  description,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  footer?: ReactNode;
  width?: number;
  description?: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEscape(onClose, open);
  useFocusTrap(ref, open);
  if (!open) return null;
  return createPortal(
    <div className="scrim" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={ref}
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        style={{ maxWidth: width }}
      >
        <header className="dialog-head">
          <h2 id={titleId}>{title}</h2>
          <IconButton icon="close" label="Close" onClick={onClose} />
        </header>
        {description ? <div className="dialog-desc">{description}</div> : null}
        <div className="dialog-body">{children}</div>
        {footer ? <footer className="dialog-foot">{footer}</footer> : null}
      </div>
    </div>,
    document.body,
  );
}

/** A panel that slides in from the right: records, references, guides. */
export function Sheet({
  open,
  onClose,
  title,
  children,
  wide,
  subtitle,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  wide?: boolean;
  subtitle?: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const titleId = useId();
  useEscape(onClose, open);
  useFocusTrap(ref, open);
  if (!open) return null;
  return createPortal(
    <div className="scrim scrim-sheet" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside
        ref={ref}
        className={`sheet${wide ? " sheet-wide" : ""}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
      >
        <header className="sheet-head">
          <div>
            <h2 id={titleId}>{title}</h2>
            {subtitle ? <div className="sheet-sub">{subtitle}</div> : null}
          </div>
          <IconButton icon="close" label="Close" onClick={onClose} />
        </header>
        <div className="sheet-body">{children}</div>
      </aside>
    </div>,
    document.body,
  );
}

export function PageHeader({
  title,
  children,
  actions,
  back,
}: {
  title: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
  back?: { href: string; label: string };
}) {
  return (
    <header className="page-head">
      {back ? (
        <a className="back-link" href={back.href}>
          <Icon name="chevronLeft" size={16} />
          {back.label}
        </a>
      ) : null}
      <div className="page-head-row">
        <div className="page-head-text">
          <h1>{title}</h1>
          {children ? <div className="page-head-sub">{children}</div> : null}
        </div>
        {actions ? <div className="page-head-actions">{actions}</div> : null}
      </div>
    </header>
  );
}

/** Shown while a screen loads: words, never an empty spinner. */
export function Loading({ children = "Getting this ready…" }: { children?: ReactNode }) {
  return (
    <div className="loading">
      <Working>{children}</Working>
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}
