import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import { createPortal } from "react-dom";
import { api, fileUrl, previewUrl } from "../api/client";
import type { HealthRecord } from "../api/types";
import { useApp } from "../app/state";
import { isDiscuss, isLockedNow, longDate } from "../lib/format";
import { measured } from "../lib/labs";
import { firstResult, frameTable, pageRows, positionedRows, reportRows, type Located, type ReportRow } from "../lib/report";
import { errorWords, useResource } from "../lib/hooks";
import { evidenceLine, pictureBox, sourcePage, usePdfPage, type Box } from "../lib/page";
import type { QuestionDraft } from "./VisitQuestions";
import { Icon } from "./Icon";
import { Button, IconButton, useFocusTrap } from "./ui";

const ReportGuide = lazy(() => import("./ReportGuide").then(m => ({ default: m.ReportGuide })));

type Report = { memberId: string; recordId?: string };
type Props = {
  report?: Report;
  fileId: string;
  name: string;
  onClose: () => void;
  note?: string | null;
  record?: HealthRecord | null;
};

export function ReadReportButton({ fileId, memberId, recordId, name }: Report & { fileId: string; name?: string }) {
  const [open, setOpen] = useState(false);
  const { memberById } = useApp();
  const person = memberById(memberId);
  // WebKit doesn't move focus to a clicked button automatically. Record the
  // trigger itself and restore it after the top-layer dialog is gone.
  const opener = useRef<HTMLButtonElement | null>(null);
  useLayoutEffect(() => {
    if (!open && opener.current?.isConnected) {
      opener.current.focus({ preventScroll: true });
      opener.current = null;
    }
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const close = () => { opener.current = null; setOpen(false); };
    window.addEventListener("hashchange", close);
    return () => window.removeEventListener("hashchange", close);
  }, [open]);
  if (!person || isLockedNow(person)) return null;
  return <>
    <Button size="sm" icon="book" onClick={e => {
      opener.current = e.currentTarget;
      setOpen(true);
    }}>Read report</Button>
    {open && createPortal(<DocumentViewer fileId={fileId} name={name || "Lab report"} report={{ memberId, recordId }}
      onClose={() => setOpen(false)} />, document.body)}
  </>;
}

export function DocumentViewer(props: Props) {
  return <Viewer key={`${props.fileId}-${props.record?.id ?? ""}-${props.report?.memberId ?? ""}-${props.report?.recordId ?? ""}`} {...props} />;
}

function Viewer({ fileId, name, onClose, note, record, report }: Props) {
  const { memberById } = useApp();
  const selected = record?.file_id && record.file_id !== fileId ? null : record;
  const memberId = report?.memberId ?? (selected?.file_id === fileId && !selected.held &&
    (selected.kind === "lab" || selected.kind === "document") ? selected.member_id : null);
  // Keep edits across pages and text view only for the life of this report dialog.
  const [drafts, setDrafts] = useState<Record<string, QuestionDraft | "saved" | undefined>>({});
  const [read, setRead] = useState(!!report);
  const [mode, setMode] = useState<"guide" | "text" | "none">(report ? "guide" : "text");
  const [focus, setFocus] = useState(report?.recordId ?? (selected?.kind === "lab" ? selected.id : undefined));
  const [manualPage, setPage] = useState<number | null>(null);
  const [count, setCount] = useState(0);
  const [password, setPassword] = useState("");
  const [zoom, setZoom] = useState(1);
  const [framing, frame] = useState<"auto" | "page" | "table">(report ? "table" : "auto");
  const stage = useRef<HTMLDivElement>(null);
  const [space, setSpace] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const el = stage.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const sizes = new ResizeObserver(([{ contentRect: { width, height } }]) => setSpace({ width, height }));
    sizes.observe(el);
    return () => sizes.disconnect();
  }, []);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [brightness, setBrightness] = useState(100);
  const [contrast, setContrast] = useState(100);
  const [invert, setInvert] = useState(false);
  const [failed, setFailed] = useState(false);
  const drag = useRef<{ x: number; y: number; px: number; py: number } | null>(null);
  const rootRef = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    // The top layer makes the page underneath inert for keyboard users and VoiceOver.
    const dialog = rootRef.current;
    if (!dialog) return;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  useFocusTrap(rootRef, true);

  const info = useResource((signal) => api.fileInfo(fileId, signal), [fileId]);
  const file = info.data;
  const pdf = file?.kind === "pdf" || file?.mime?.split(";")[0]?.trim().toLowerCase() === "application/pdf";
  const canGuide = memberId && (pdf || file?.kind === "image");
  const guide = mode === "guide" && !!memberId;
  const labs = useResource(signal => read && memberId ? api.reportLabs(memberId, fileId, signal) : Promise.resolve([]),
    [read, memberId, fileId]);
  const textFile = useResource((signal) => file?.has_text ? api.fileText(fileId, signal) : Promise.resolve(null), [fileId, file?.has_text]);
  const text = textFile.data?.text;
  const parts = text?.split("\f");
  const rows = useMemo(() => reportRows(labs.data ?? [], fileId, text), [labs.data, fileId, text]);
  const picked = focus ? rows.find(r => r.id === focus) : firstResult(rows);
  const origin = picked ? picked.page : sourcePage(selected);
  const page = manualPage ?? origin ?? 1;
  const current = manualPage != null && picked?.page !== page ? firstResult(rows.filter(r => r.page === page)) : picked;
  const evidence = current ? current.line : evidenceLine(selected);
  const locations = useMemo(() => guide ? pageRows(rows, page, current?.id) : [], [guide, rows, page, current?.id]);
  const lines = locations.length ? locations.map(r => r.line) : undefined;
  const loading = guide && (labs.loading || (!!file?.has_text && textFile.loading));
  const image = usePdfPage(pdf && !loading ? fileId : null, page, password,
    !guide && page === (current ? current.page : origin) ? evidence : "", lines);
  const located = positionedRows(locations, image.boxes);
  const marked = located.some(r => r.row.id === current?.id);
  const near = marked && (framing === "table" || (framing === "auto" && (space.width < 520 || space.height < 395)));
  const aligned = pdf && parts?.length === count;
  const readable = (aligned ? parts?.[page - 1] : text)?.trim();
  const mark = guide ? null : image.box ?? (current ? current.page === page ? current.box : null : pictureBox(selected, page));
  const who = selected || memberId ? memberById(memberId ?? selected?.member_id) : null;
  const firstLine = selected?.summary?.split(/\n|(?<=\.)\s/)[0]?.trim() || null;
  const about = read ? [who?.name, current?.point.provider].filter(Boolean).join(" · ") :
    [who?.name, selected?.occurred_at ? longDate(selected.occurred_at) : null, firstLine].filter(Boolean).join(", ");
  const url = pdf ? image.url : file ? previewUrl(fileId) : null;
  const error = image.error || info.error;
  useEffect(() => {
    if (image.count) setCount(image.count);
  }, [image.count]);

  const fit = useCallback(() => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
    drag.current = null;
  }, []);
  const choose = (row: ReportRow) => {
    if (row.page && row.page !== page) {
      setFailed(false);
      fit();
    }
    setFocus(row.id);
    setPage(null);
  };
  const go = useCallback((number: number) => {
    if (number < 1 || number > (count || 1) || !Number.isInteger(number)) return;
    setPage(number);
    setFailed(false);
    fit();
  }, [count, fit]);

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement ||
          e.target instanceof HTMLSelectElement || e.metaKey || e.altKey || e.ctrlKey) return;
      if (e.key === "+" || e.key === "=") setZoom((z) => Math.min(6, z * 1.25));
      else if (e.key === "-") setZoom((z) => Math.max(0.5, z / 1.25));
      else if (e.key === "0") { frame("page"); fit(); }
      else if (e.key === "ArrowLeft") go(page - 1);
      else if (e.key === "ArrowRight") go(page + 1);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [page, go, fit]);

  const onDown = (e: ReactPointerEvent) => {
    if (!url || failed || e.button !== 0 || (e.target as Element).closest("button")) return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    drag.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y };
  };
  const onMove = (e: ReactPointerEvent) => {
    if (!drag.current) return;
    setPan({ x: drag.current.px + e.clientX - drag.current.x, y: drag.current.py + e.clientY - drag.current.y });
  };
  const reset = () => {
    fit();
    frame("page");
    setBrightness(100);
    setContrast(100);
    setInvert(false);
  };

  return (
    <dialog className={`viewer${guide ? " viewer-guide" : ""}`} aria-modal="true" aria-label={`Viewing ${name}`} ref={rootRef}
      onCancel={e => { e.preventDefault(); onClose(); }}>
      <header className="viewer-bar">
        <div className="viewer-title">
          <Icon name="document" size={18} />
          <span className="viewer-name">
            <span>{read ? file?.original_name || "Lab report" : name}</span>
            {about ? <span className="viewer-about">{about}</span> : null}
          </span>
          {note ? <span className="viewer-note">{note}</span> : null}
        </div>
        <div className="viewer-tools">
          <IconButton icon="zoomOut" label="Zoom out" onClick={() => setZoom((z) => Math.max(0.5, z / 1.25))} />
          <span className="viewer-zoom num">{Math.round(zoom * 100)}%</span>
          <IconButton icon="zoomIn" label="Zoom in" onClick={() => setZoom((z) => Math.min(6, z * 1.25))} />
          <IconButton icon="fit" label="Fit to window" onClick={() => { frame("page"); fit(); }} />
          <span className="viewer-sep" />
          <label className="viewer-slider">
            <Icon name="sun" size={16} />
            <span className="sr-only">Brightness</span>
            <input type="range" min={40} max={200} value={brightness} onChange={(e) => setBrightness(Number(e.target.value))} />
          </label>
          <label className="viewer-slider">
            <Icon name="contrast" size={16} />
            <span className="sr-only">Contrast</span>
            <input type="range" min={40} max={250} value={contrast} onChange={(e) => setContrast(Number(e.target.value))} />
          </label>
          <button type="button" className={`viewer-toggle${invert ? " on" : ""}`} aria-pressed={invert} onClick={() => setInvert((v) => !v)}>
            <Icon name="invert" size={16} />
            Invert
          </button>
          <Button size="sm" variant="quiet" onClick={reset}>Reset</Button>
          <span className="viewer-sep" />
          {canGuide && (
            <button type="button" className={`viewer-toggle${guide ? " on" : ""}`} aria-pressed={guide}
              onClick={() => { setRead(true); setMode(guide ? "none" : "guide"); }}>
              <Icon name="book" size={16} /> Results
            </button>
          )}
          {text || evidence ? (
            <button type="button" className={`viewer-toggle${mode === "text" ? " on" : ""}`} aria-pressed={mode === "text"} onClick={() => setMode(mode === "text" ? "none" : "text")}>
              <Icon name="document" size={16} />
              Text
            </button>
          ) : null}
          <a className="btn btn-quiet btn-sm" href={fileUrl(fileId)} download={file?.original_name || name} aria-label="Save the original">
            <Icon name="download" size={16} />
            <span>Original</span>
          </a>
        </div>
        <IconButton icon="close" label="Close viewer" data-autofocus onClick={onClose} />
      </header>
      <div className="viewer-body">
        <div className="viewer-paper">
          <div
            className="viewer-stage" ref={stage}
            onPointerDown={onDown}
            onPointerMove={onMove}
            onLostPointerCapture={() => (drag.current = null)}
            onWheel={(e) => {
              if (!url || failed) return;
              if (!e.ctrlKey && !e.metaKey && Math.abs(e.deltaY) < 40) {
                setPan((p) => ({ x: p.x - e.deltaX, y: p.y - e.deltaY }));
                return;
              }
              setZoom((z) => Math.min(6, Math.max(0.5, z * (e.deltaY < 0 ? 1.1 : 0.9))));
            }}
          >
            {error?.code === "needs_password" ? (
              <OpenPdf message={errorWords(error)} onOpen={(value) => value === password ? image.retry() : setPassword(value)} />
            ) : failed || error ? (
              <div className="viewer-missing">
                <p role="alert">{error ? errorWords(error) : "There is no picture of this document to show yet."}</p>
                {page !== 1 ? <button className="viewer-toggle" onClick={() => go(1)}>Go to the first page</button> : null}
                <a className="btn btn-secondary btn-md" href={fileUrl(fileId)} download={file?.original_name || name}>
                  <Icon name="download" size={18} />
                  <span>Save the original</span>
                </a>
              </div>
            ) : !url ? <span role="status">Opening page {page}…</span> : (
              <PageImage
                key={url} src={url} alt={pdf ? `Page ${page} from ${name}` : `Page from ${name}`}
                box={mark} onFailure={() => setFailed(true)} located={located} current={current} choose={choose}
                space={space} near={near}
                transform={`translate(${pan.x}px, ${pan.y}px) scale(${zoom})`}
                filter={`brightness(${brightness}%) contrast(${contrast}%)${invert ? " invert(1)" : ""}`}
              />
            )}
          </div>
          {count > 1 || (guide && marked) ? (
            <nav className="viewer-pages" aria-label="Document pages">
              {count > 1 && <>
              <IconButton icon="chevronLeft" label="Previous page" disabled={page <= 1} onClick={() => go(page - 1)} />
              <form key={page} onSubmit={(e) => {
                e.preventDefault();
                go(Number((e.currentTarget.elements.namedItem("page") as HTMLInputElement).value));
              }}>
                <span aria-live="polite" className="sr-only">Page {page} of {count}</span>
                <input name="page" aria-label="Go to page" className="num" min={1} max={count} step={1} type="number"
                  defaultValue={page} onBlur={(e) => { e.currentTarget.value = String(page); }} />
                <span aria-hidden="true">of {count}</span>
              </form>
              <IconButton icon="chevronRight" label="Next page" disabled={page >= count} onClick={() => go(page + 1)} />
              </>}
              {guide && marked && <button type="button" className="viewer-toggle report-frame" onClick={() => {
                fit();
                frame(near ? "page" : "table");
              }}>
                <Icon name={near ? "fit" : "zoomIn"} size={16} />{near ? "Full page" : "Zoom to results"}
              </button>}
              {!guide && origin && origin <= count && page !== origin ?
                <button type="button" className="viewer-toggle on" onClick={() => go(origin)}>Back to result</button> : null}
            </nav>
          ) : null}
        </div>
        {guide && memberId ? <Suspense fallback={<span role="status">Opening results…</span>}>
          <ReportGuide memberId={memberId} rows={rows} current={current} series={labs.data ?? []}
            draft={current && drafts[current.id]}
            updateDraft={value => current && setDrafts(prev => ({ ...prev, [current.id]: value }))}
            choose={choose} page={page} loading={loading || (image.loading && !!current?.line)} error={labs.error ? errorWords(labs.error) : undefined}
            retry={labs.reload} marked={!!url && !failed && marked} />
        </Suspense> : null}
        {(text || evidence) && mode === "text" ? (
          <aside key={page} className="viewer-text" aria-label="The text of the document">
            {evidence && (current ? !current.page || current.page === page : !origin || page === origin) ? (
              <section className="viewer-evidence">
                <h2>Text Haven read{mark && url && !failed ? " · Highlighted" : ""}</h2>
                <p>{evidence}</p>
                <small>Check the reading against the original.</small>
              </section>
            ) : null}
            {text ? <>
              <h2>{aligned && count > 1 ? `Text on page ${page}` : "Document text"}</h2>
              <p className="viewer-text-body">{readable || "No text was read on this page."}</p>
            </> : null}
          </aside>
        ) : null}
      </div>
    </dialog>
  );
}

function OpenPdf({ message, onOpen }: { message: string; onOpen: (value: string) => void }) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, []);
  return (
    <form className="viewer-password" autoComplete="off" onSubmit={(e) => {
      e.preventDefault();
      if (input.current?.value) onOpen(input.current.value);
    }}>
      <strong>Open the original PDF</strong>
      <span role="status">{message}</span>
      <input ref={input} type="password" autoComplete="off" required maxLength={1024} aria-label="PDF password" />
      <Button type="submit" variant="secondary">Open PDF</Button>
      <small>Haven forgets this password when you close the viewer.</small>
    </form>
  );
}

function PageImage({ src, alt, transform, filter, box, onFailure, located, current, choose, near, space }: {
  near: boolean; space: { width: number; height: number };
  located: Located[]; current?: ReportRow; choose: (row: ReportRow) => void;
  src: string; alt: string; transform: string; filter: string; box: Box | null; onFailure: () => void;
}) {
  const [aspect, setAspect] = useState<number>();
  const table = near && aspect && current ? frameTable(space.width, space.height, aspect, located, current.id) : null;
  return (
    <div className="viewer-image" style={{
      transform: table ? transform + ` translate(${table.x}px, ${table.y}px)` : transform,
      width: table?.width ?? (aspect ? `min(92cqw, ${92 * aspect}cqh)` : 0),
    }}>
      <img src={src} alt={alt} draggable={false} onError={onFailure} style={{ filter }}
        onLoad={({ currentTarget: el }) => setAspect(el.naturalWidth / el.naturalHeight)} />
      {aspect && located.map(({ row, box: [x, y, w, h] }) => (
        <button type="button" key={row.id} aria-pressed={current?.id === row.id} onClick={() => choose(row)}
          className={`report-pin${isDiscuss(row.point.flag) ? " is-flagged" : ""}`}
          aria-label={`On the page, ${row.series.title}, ${measured(row.point, row.series.unit)}`}
          style={{ left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` }} />
      ))}
      {box && aspect ? <span className="viewer-mark" aria-hidden="true"
        style={{ left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${box[2] * 100}%`, height: `${box[3] * 100}%` }} /> : null}
    </div>
  );
}
