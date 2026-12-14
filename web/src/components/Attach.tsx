// Adding a photo or file to a question, on Today and in Ask Haven. Photos go with the
// question (POST /api/upload, sent as attachments). Any other file is imported into the chosen
// person's records (POST /api/imports) so the answer can use it, and shows as a chip:
// "Added lab_report.pdf to Elena's records".

import { useCallback, useEffect, useRef, useState, type ClipboardEvent, type DragEvent } from "react";
import { useLocalPhoto } from "../lib/localPhoto";
import type { Import, Member } from "../api/types";
import { firstName, possessive } from "../lib/format";
import { Icon } from "./Icon";
import { IconButton } from "./ui";

export interface ChatAttachment {
  key: string;
  kind: "image" | "record";
  name: string;
  url: string | null; // a photo already in the vault
  draft?: File; // only while waiting to send
  file_id: string | null; // photos, once uploaded
  import_id: string | null; // other files, once handed to the importer
  state: "working" | "ready" | "failed";
  member: string; // "Elena's" / "your" / "the family's", fixed when added
  /** Why it failed or what it needs, in the server's words. */
  reason?: string | null;
  /** Handed to the importer, still being read (it can be sent with the question meanwhile). */
  reading?: boolean;
  /** Read, but nobody has checked what Haven read yet: the chip opens the review. */
  unchecked?: boolean;
}

const IMAGE_NAME = /\.(jpe?g|png|gif|webp|heic|heif)$/i;

export function isImage(f: File): boolean {
  return f.type.startsWith("image/") || IMAGE_NAME.test(f.name);
}

export function whoseRecords(m: Member | undefined | null): string {
  if (!m) return "the family's";
  return m.relation?.toLowerCase() === "me" ? "your" : possessive(firstName(m.name));
}

/** A record chip's state from its import, as the server sees it (QA: chips said "Added"
 *  while Haven was still reading, or before anyone had checked what it read). */
export function chipFromImport(imp: Import): Partial<ChatAttachment> {
  if (imp.status === "failed") return { state: "failed", reading: false, unchecked: false, reason: imp.message ?? null };
  if (imp.status === "queued" || imp.status === "reading") return { state: "ready", reading: true, unchecked: false, reason: null };
  if (imp.status === "needs_review" || imp.needs)
    return {
      state: "ready",
      reading: false,
      unchecked: imp.needs !== "member" && imp.needs !== "password",
      reason: imp.needs === "member" ? "Haven needs to know whose this is. See Add a record." : imp.needs === "password" ? "It needs its password. See Add a record." : null,
    };
  return { state: "ready", reading: false, unchecked: false, reason: null };
}

export function attachmentWords(a: ChatAttachment): string {
  if (a.draft && a.kind === "record" && a.state === "ready") return `${a.name} · Adds to ${a.member} records on send`;
  if (a.kind === "image") return a.state === "failed" ? `${a.name} could not be attached` : a.state === "working" ? `Attaching ${a.name}…` : a.name;
  if (a.state === "failed") return a.reason ? `${a.name} was not added. ${a.reason}` : `${a.name} could not be added`;
  if (a.state === "working") return `Adding ${a.name}…`;
  if (a.reading) return `Reading ${a.name}…`;
  if (a.unchecked) return `${a.name}: read. Not yet checked: open to check`;
  if (a.reason) return `${a.name}: ${a.reason}`;
  return `Added ${a.name} to ${a.member} records`;
}

let seq = 0;

export function useChatAttachments(member: Member | undefined | null) {
  const owner = member?.id ?? null;
  const forWhom = whoseRecords(member);
  const [pending, setPending] = useState<{ owner: string | null; items: ChatAttachment[] }>({ owner, items: [] });
  const items = pending.owner === owner ? pending.items : [];
  useEffect(() => {
    setPending((prev) => prev.owner === owner ? prev : { owner, items: [] });
  }, [owner]);
  const setItems = useCallback((items: ChatAttachment[]) => setPending({ owner, items }), [owner]);
  const add = useCallback((files: File[]) => {
    const added = files.map((f): ChatAttachment => {
      const image = isImage(f);
      return {
        key: `a${++seq}`,
        kind: image ? "image" : "record",
        name: f.name || (image ? "Photo" : "File"),
        url: null, draft: f, file_id: null, import_id: null,
        state: "ready", member: forWhom,
      };
    });
    setPending((prev) => ({ owner, items: [...(prev.owner === owner ? prev.items : []), ...added] }));
  }, [owner, forWhom]);
  const remove = useCallback((key: string) => {
    setPending((prev) => ({ ...prev, items: prev.items.filter((x) => x.key !== key) }));
  }, []);
  const clear = useCallback(() => setItems([]), [setItems]);
  return { items, setItems, add, remove, clear, busy: items.some((x) => x.state === "working") };
}

/** Files from a paste (screenshots, copied files). */
export function pastedFiles(e: ClipboardEvent): File[] {
  return Array.from(e.clipboardData?.files ?? []);
}

/** Files from a drop, or [] for a drag that carries none. */
export function droppedFiles(e: DragEvent): File[] {
  return Array.from(e.dataTransfer?.files ?? []);
}

/** The round "+" next to the question box. */
export function AttachButton({ onFiles, disabled }: { onFiles: (files: File[]) => void; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button
        type="button"
        className="attach-btn"
        aria-label="Add a photo or file"
        title="Add a photo or file"
        disabled={disabled}
        onClick={() => input.current?.click()}
      >
        <Icon name="plus" size={18} strokeWidth={2} />
      </button>
      <input
        ref={input}
        type="file"
        hidden
        multiple
        onChange={(e) => {
          onFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </>
  );
}

export function AttachmentImage({ item, alt }: { item: ChatAttachment; alt: string }) {
  const preview = useLocalPhoto(item.draft);
  const src = item.url ?? preview;
  return src ? <img src={src} alt={alt} /> : null;
}

export function AttachmentChips({ items, onRemove }: { items: ChatAttachment[]; onRemove?: (key: string) => void }) {
  if (!items.length) return null;
  return (
    <ul className="attach-chips">
      {items.map((a) => (
        <li key={a.key} className={`attach-chip is-${a.state} is-${a.kind}${a.reading ? " is-reading" : ""}${(a.reason || a.unchecked) && a.state === "ready" ? " is-needs" : ""}`}>
          {a.kind === "image" && (a.url || a.draft) ? <AttachmentImage item={a} alt="" /> : <Icon name={a.state === "failed" ? "info" : a.state === "ready" && !a.reading && !a.reason && !a.unchecked ? "checkCircle" : "document"} size={16} />}
          {a.unchecked && a.import_id ? (
            <a href={`#/add/review/${a.import_id}`} title={attachmentWords(a)}>
              {attachmentWords(a)}
            </a>
          ) : (
            <span title={attachmentWords(a)}>{attachmentWords(a)}</span>
          )}
          {onRemove ? <IconButton icon="close" size={14} label={`Remove ${a.name}`} onClick={() => onRemove(a.key)} /> : null}
        </li>
      ))}
    </ul>
  );
}
