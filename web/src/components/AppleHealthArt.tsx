// Small drawings for the Apple Health guide: one phone screen per step. Simplified on
// purpose (not a copy of Apple's screens) so they stay true as iOS changes.

const INK = "var(--ink)";
const SOFT = "var(--ink-soft)";
const LINE = "var(--line)";
const HI = "var(--forest)";

function Phone({ children, label }: { children: React.ReactNode; label: string }) {
  return (
    <svg viewBox="0 0 120 200" className="phone-art" role="img" aria-label={label}>
      <rect x="4" y="4" width="112" height="192" rx="18" fill="var(--surface)" stroke={LINE} strokeWidth="2" />
      <rect x="44" y="10" width="32" height="7" rx="3.5" fill={LINE} />
      {children}
    </svg>
  );
}

const rows = (y0: number, n: number, highlight = -1) =>
  Array.from({ length: n }, (_, i) => (
    <g key={i}>
      <rect x="14" y={y0 + i * 18} width="92" height="13" rx="4" fill={i === highlight ? "var(--sage)" : "var(--oat)"} />
      {i === highlight ? <rect x="20" y={y0 + i * 18 + 5} width="58" height="3" rx="1.5" fill={HI} /> : null}
    </g>
  ));

export function AppleHealthStep({ step }: { step: number }) {
  switch (step) {
    case 0:
      return (
        <Phone label="The Health app, Summary tab">
          <text x="14" y="40" fontSize="11" fontWeight="600" fill={INK} fontFamily="var(--font-body)">Summary</text>
          {rows(50, 6)}
          <rect x="4" y="166" width="112" height="30" fill="var(--oat)" />
          <circle cx="36" cy="180" r="6" fill={HI} />
          <circle cx="84" cy="180" r="6" fill={LINE} />
        </Phone>
      );
    case 1:
      return (
        <Phone label="Tap your picture at the top right">
          <text x="14" y="40" fontSize="11" fontWeight="600" fill={INK} fontFamily="var(--font-body)">Summary</text>
          <circle cx="96" cy="36" r="9" fill="var(--clay)" />
          <circle cx="96" cy="36" r="14" fill="none" stroke={HI} strokeWidth="2" />
          {rows(56, 5)}
        </Phone>
      );
    case 2:
      return (
        <Phone label="Export All Health Data, near the bottom of the list">
          <circle cx="60" cy="38" r="12" fill="var(--clay)" />
          {rows(60, 5, 4)}
          <text x="22" y="140" fontSize="5.4" fill={HI} fontFamily="var(--font-body)" fontWeight="600">Export All Health Data</text>
        </Phone>
      );
    case 3:
      return (
        <Phone label="Wait while it prepares the file">
          <circle cx="60" cy="92" r="18" fill="none" stroke={LINE} strokeWidth="4" />
          <path d="M60 74 a18 18 0 0 1 18 18" fill="none" stroke={HI} strokeWidth="4" strokeLinecap="round" />
          <text x="60" y="132" fontSize="7" textAnchor="middle" fill={SOFT} fontFamily="var(--font-body)">Exporting…</text>
        </Phone>
      );
    case 4:
      return (
        <Phone label="Share with AirDrop to your Mac">
          <rect x="4" y="96" width="112" height="100" rx="14" fill="var(--oat)" />
          <circle cx="34" cy="130" r="12" fill="var(--sage)" stroke={HI} strokeWidth="2" />
          <path d="M28 132 a6 6 0 1 1 12 0 M24 135 a10 10 0 1 1 20 0" fill="none" stroke={HI} strokeWidth="1.6" strokeLinecap="round" />
          <circle cx="66" cy="130" r="12" fill="var(--surface)" />
          <circle cx="96" cy="130" r="12" fill="var(--surface)" />
          <text x="34" y="156" fontSize="6" textAnchor="middle" fill={INK} fontFamily="var(--font-body)">AirDrop</text>
        </Phone>
      );
    default:
      return (
        <svg viewBox="0 0 200 140" className="phone-art mac-art" role="img" aria-label="Drop the file into Haven on your Mac">
          <rect x="6" y="6" width="188" height="110" rx="10" fill="var(--surface)" stroke={LINE} strokeWidth="2" />
          <rect x="6" y="6" width="46" height="110" rx="10" fill="var(--oat)" />
          <rect x="64" y="26" width="116" height="70" rx="12" fill="var(--sage)" stroke={HI} strokeWidth="1.5" strokeDasharray="4 4" />
          <rect x="108" y="44" width="28" height="34" rx="4" fill="var(--surface)" stroke={HI} strokeWidth="1.5" />
          <text x="122" y="66" fontSize="7" textAnchor="middle" fill={HI} fontFamily="var(--font-body)" fontWeight="600">zip</text>
          <rect x="80" y="118" width="40" height="8" rx="2" fill={LINE} />
        </svg>
      );
  }
}
