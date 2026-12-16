// Settings: privacy, backup, emergency number, appearance, passcodes, about, and Advanced
// (the only place models, memory and quality options appear, design §2).

import { useEffect, useRef, useState } from "react";
import { clearNotNow, extraName, levelName, sizeWords, type Extra } from "../lib/extras";
import { api } from "../api/client";
import type { EmergencyNumbers, ModelStatus, VaultUsage } from "../api/types";
import { useApp } from "../app/state";
import { Avatar } from "../components/Avatar";
import { Icon, type IconName } from "../components/Icon";
import { Button, Dialog, ErrorNote, Field, Notice, PageHeader, Progress, Segmented, Select, Switch, TextInput } from "../components/ui";
import { bytesLabel, isoDate } from "../lib/format";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { navigate, type Route } from "../lib/router";
import { clearPrivateViews } from "../lib/privacy";
import { lockProtectedProfiles, profileSessionChanged } from "../lib/profileSession";
import { hasShell, openExternal, revealInFinder } from "../lib/shell";
import { readCjkFont, readZhTheme, setCjkFont, setZhTheme, ZH_THEMES } from "../lib/zhPreferences";

const SECTIONS: { id: string; label: string; icon: IconName }[] = [
  { id: "privacy", label: "Privacy", icon: "lock" },
  { id: "backup", label: "Backup and restore", icon: "disk" },
  { id: "emergency", label: "Emergency number", icon: "phone" },
  { id: "appearance", label: "Appearance", icon: "sun" },
  { id: "passcodes", label: "Profile passcodes", icon: "people" },
  { id: "about", label: "About Haven", icon: "leaf" },
  { id: "advanced", label: "Advanced", icon: "settings" },
];

function Row({ title, children, aside }: { title: string; children?: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <div className="set-row">
      <div className="set-row-text">
        <h3>{title}</h3>
        {children ? <div className="set-row-body">{children}</div> : null}
      </div>
      {aside ? <div className="set-row-aside">{aside}</div> : null}
    </div>
  );
}

function Check({ ok, children }: { ok: boolean | null; children: React.ReactNode }) {
  return (
    <li className={`set-check${ok === false ? " is-off" : ""}`}>
      <Icon name={ok === false ? "info" : "checkCircle"} size={17} />
      <span>{children}</span>
    </li>
  );
}

/** "~/Library/Application Support/Haven", shortened in the middle when long. */
export function friendlyPath(path: string, max = 52): string {
  let p = path.replace(/^\/Users\/[^/]+/, "~").replace(/^\/private\/var\/[^/]+\//, "/");
  if (p.length <= max) return p;
  const keep = max - 1;
  const head = Math.ceil(keep * 0.45);
  p = `${p.slice(0, head)}…${p.slice(p.length - (keep - head))}`;
  return p;
}

function Privacy() {
  const { status } = useApp();
  const usage = useResource<VaultUsage>(() => api.usage(), []);
  const v = status.vault;
  const u = usage.data;
  const path = v.path ?? "~/Library/Application Support/Haven";
  const recordsBytes = u ? u.db_bytes + u.files_bytes : 0;
  return (
    <>
      <Row title="Your private records">
        <ul className="set-checks">
          <Check ok>No Haven account or cloud storage. Your vault lives on this Mac.</Check>
          <Check ok>This Mac reads records and runs answers locally. Downloads fetch the models.</Check>
          <Check ok>No analytics or tracking of any kind.</Check>
          <Check ok>A temporary local connection lets you receive selected Apple Health readings or scanned pages, or send a visit report to iPhone. Each transfer needs your approval.</Check>
          <Check ok>Source links open in your browser. Copies you export, print or save are outside the vault.</Check>
          {u ? (
            <Check ok={u.outbound_since_launch === 0 ? true : null}>
              {u.outbound_since_launch === 0
                ? "No model download connections since Haven opened."
                : `The model downloader has opened ${u.outbound_since_launch} ${u.outbound_since_launch === 1 ? "connection" : "connections"} since Haven opened.`}
            </Check>
          ) : null}
          <Check ok={v.encrypted && v.key_store !== "file"}>
            {!v.encrypted ? "This development vault is unencrypted. Use fictional data only."
              : v.key_store === "keychain" ? "Your records are encrypted. The key is in your Mac’s login Keychain."
              : v.key_store === "file" ? "Your records are encrypted, but the key is saved beside the database. Anyone with a copy of the folder could read it."
              : v.key_store === "temporary" ? "This temporary vault is encrypted. Its key is in memory."
              : "Your records are encrypted."}
          </Check>
          <Check ok={v.filevault}>
            {v.filevault === true ? "FileVault is on, so the whole disk is encrypted." : v.filevault === false ? "FileVault is off. Turn it on in System Settings, Privacy and Security, to protect everything on this Mac." : "Haven could not tell whether FileVault is on."}
          </Check>
        </ul>
        {u?.listening.length ? (
          <details className="tech">
            <summary>Technical details</summary>
            <p className="soft small">
              The vault API listens on {u.listening.join(", ")}. Only this Mac can reach these addresses. The iPhone receiver is separate and opens only when you start pairing.
            </p>
          </details>
        ) : null}
      </Row>
      <Row
        title="Where your records are"
        aside={
          v.path && hasShell() ? (
            <Button size="sm" icon="records" onClick={() => revealInFinder(v.path!)}>
              Show in Finder
            </Button>
          ) : undefined
        }
      >
        <p className="friendly-path" title={path}>
          {friendlyPath(path)}
        </p>
        {u ? (
          <dl className="usage">
            <div>
              <dt>Your records</dt>
              <dd className="num">
                {`${u.records.toLocaleString("en-US")} records and ${u.files.toLocaleString("en-US")} ${u.files === 1 ? "file" : "files"}, ${bytesLabel(recordsBytes)}`}
              </dd>
            </div>
            <div>
              <dt>What Haven needs to work offline</dt>
              <dd className="num">{bytesLabel(u.models_bytes)}</dd>
            </div>
          </dl>
        ) : usage.error ? (
          <p className="soft small">{errorWords(usage.error)}</p>
        ) : null}
        {u && u.models_bytes > 0 ? (
          <p className="soft small">
            To free space, remove versions you do not use in <a href="#/settings/advanced">Advanced</a>. Your records are not affected.
          </p>
        ) : null}
      </Row>
    </>
  );
}

/** "Choose a backup", then its passphrase. Used in Settings and at first run. */
export function RestoreBackup({ label = "Choose a backup", variant = "secondary" }: { label?: string; variant?: "secondary" | "quiet" }) {
  const [file, setFile] = useState<File | null>(null);
  const [pass, setPass] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const close = () => {
    setFile(null);
    setPass("");
    setError(null);
  };
  return (
    <>
      <label className={`btn btn-${variant} btn-md`}>
        <Icon name="upload" size={18} />
        <span>{label}</span>
        <input
          type="file"
          accept=".havenbackup,.zip"
          className="sr-only"
          onChange={(e) => {
            // A new file starts clean: no passphrase or error from the last one (QA).
            setPass("");
            setError(null);
            setFile(e.target.files?.[0] ?? null);
            e.target.value = "";
          }}
        />
      </label>
      <Dialog
        open={!!file}
        onClose={close}
        title="Restore this backup?"
        footer={
          <>
            <Button variant="quiet" onClick={close}>
              Cancel
            </Button>
            <Button type="submit" form="restore-form" variant="primary" disabled={!pass} busy={busy}>
              Replace with the backup
            </Button>
          </>
        }
      >
        <form
          id="restore-form"
          className="stack"
          onSubmit={async (e) => {
            e.preventDefault();
            setBusy(true);
            setError(null);
            try {
              await api.restoreVault(file!, pass);
              close();
              clearPrivateViews();
            } catch (err) {
              const ae = toApiError(err);
              setError(ae.code === "wrong_passphrase" ? "That passphrase does not open this backup." : errorWords(ae));
            } finally {
              setBusy(false);
            }
          }}
        >
          <p>
            Everything in Haven now will be replaced with <strong>{file?.name}</strong>. Records added since that backup was made will be lost.
          </p>
          <Field label="The backup's passphrase">{(id) => <TextInput id={id} type="password" value={pass} onChange={(e) => setPass(e.target.value)} data-autofocus />}</Field>
          {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : null}
        </form>
      </Dialog>
    </>
  );
}

function Backup() {
  const { toast } = useApp();
  const [busy, setBusy] = useState(false);
  const [making, setMaking] = useState(false);
  const [pass, setPass] = useState("");
  const [pass2, setPass2] = useState("");
  const [passError, setPassError] = useState<string | null>(null);
  const [erase, setErase] = useState(false);
  const [typed, setTyped] = useState("");
  const [eraseModels, setEraseModels] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const backup = async () => {
    if (pass.length < 8) return setPassError("Use at least 8 characters.");
    if (pass !== pass2) return setPassError("The two passphrases do not match.");
    setBusy(true);
    setPassError(null);
    try {
      const { blob, name } = await api.exportVault(pass);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name || `Haven-backup-${isoDate(new Date())}.havenbackup`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      setMaking(false);
      setPass("");
      setPass2("");
      toast(hasShell() ? "Backup saved. Keep the passphrase somewhere safe." : "Backup saved to your downloads. Keep the passphrase somewhere safe.");
    } catch (e) {
      setPassError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <p className="soft small">Before backing up, replacing or erasing your vault, <a href="#/family">unlock every profile in Family</a>, including anyone removed from the list.</p>
      <Row title="Make a backup" aside={<Button icon="download" onClick={() => setMaking(true)}>Make a backup</Button>}>
        <p>One file with every record, document and note, locked with a passphrase you choose. Keep it somewhere safe, like an external drive. It works on any Mac with Haven, as long as you have the passphrase.</p>
      </Row>
      <Row
        title="Restore from a backup"
        aside={<RestoreBackup />}
      >
        <p>Replaces what is in Haven now with the contents of a backup.</p>
      </Row>
      <Row title="Erase everything" aside={<Button variant="danger" onClick={() => setErase(true)}>Erase everything</Button>}>
        <p>Deletes every record, document and note from this Mac, and optionally Haven's downloads. This cannot be undone. Make a backup first if you might want them later.</p>
      </Row>
      {error ? <Notice>{error}</Notice> : null}

      <Dialog
        open={making}
        onClose={() => setMaking(false)}
        title="Choose a passphrase"
        description={<p>The backup is locked with it. Haven cannot recover it for you, so write it down and keep it apart from the backup.</p>}
        footer={
          <>
            <Button variant="quiet" onClick={() => setMaking(false)}>
              Cancel
            </Button>
            <Button variant="primary" busy={busy} onClick={backup}>
              Make the backup
            </Button>
          </>
        }
      >
        <div className="stack">
          <Field label="Passphrase" hint="At least 8 characters. A few unrelated words work well.">
            {(id, d) => <TextInput id={id} aria-describedby={d} type="password" value={pass} onChange={(e) => setPass(e.target.value)} data-autofocus />}
          </Field>
          <Field label="Type it again">{(id) => <TextInput id={id} type="password" value={pass2} onChange={(e) => setPass2(e.target.value)} />}</Field>
          {passError ? <p className="field-hint field-hint-error" role="alert">{passError}</p> : null}
        </div>
      </Dialog>

      <Dialog
        open={erase}
        onClose={() => {
          setErase(false);
          setTyped("");
        }}
        title="Erase everything in Haven?"
        footer={
          <>
            <Button variant="quiet" onClick={() => setErase(false)}>
              Keep everything
            </Button>
            <Button
              variant="danger"
              disabled={typed.trim().toLowerCase() !== "erase"}
              onClick={async () => {
                try {
                  await api.eraseVault(eraseModels);
                  clearPrivateViews();
                  window.location.hash = "";
                  window.location.reload();
                } catch (e) {
                  setError(errorWords(toApiError(e)));
                  setErase(false);
                }
              }}
            >
              Erase everything
            </Button>
          </>
        }
      >
        <div className="stack">
          <p>Every person, record, document, conversation and visit will be deleted from this Mac. There is no undo.</p>
          <label className="check">
            <input type="checkbox" checked={eraseModels} onChange={(e) => setEraseModels(e.target.checked)} />
            <span>Also delete Haven's downloads. You would need to download them again to use Haven.</span>
          </label>
          <Field label="To confirm, type erase">{(id) => <TextInput id={id} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" data-autofocus />}</Field>
        </div>
      </Dialog>
    </>
  );
}

/** The same rule as the server: digits, maybe a leading + and spaces or dashes. */
export function emergencyNumberProblem(n: string): string | null {
  const v = n.trim();
  if (!v) return "Type the number you would call for an ambulance.";
  if (!/^\+?[0-9][0-9 -]*$/.test(v)) return "Use digits only, like 911 or 112.";
  const digits = v.replace(/\D/g, "").length;
  if (digits < 2) return "An emergency number has at least 2 digits, like 911 or 112.";
  if (digits > 15) return "That is longer than any phone number. Use at most 15 digits.";
  return null;
}

function Emergency() {
  const { settings, saveSettings, toast } = useApp();
  const list = useResource<EmergencyNumbers[]>(() => api.emergencyNumbers(), []);
  const [number, setNumber] = useState(settings?.emergency_number ?? "");
  const [choice, setChoice] = useState<string | null>(null); // "other" before a number is saved
  const [countryError, setCountryError] = useState<string | null>(null);
  const [numberError, setNumberError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const numberRef = useRef<HTMLInputElement>(null);
  const saved = settings?.emergency_number;
  useEffect(() => {
    if (saved) setNumber(saved);
  }, [saved]);
  if (!settings) return <ErrorNote message="Settings could not be opened just now." />;
  const countries = list.data ?? [];
  // Older servers may not list China yet; keep the China option available.
  if (countries.length && !countries.some((c) => c.country === "CN")) {
    countries.unshift({ country: "CN", name: "China", emergency: "120", crisis: "120", crisis_name: "the emergency number" });
  }
  const known = countries.find((c) => c.country === settings.country && c.emergency);
  // "Somewhere else": chosen just now, saved as country null, or a number that is not the country's.
  const other = choice === "other" || settings.country === null || !known || known.emergency !== settings.emergency_number;
  const otherEntry = countries.find((c) => c.emergency === null);
  const selectValue = other ? otherEntry?.country ?? "other" : known!.country;
  const saveNumber = async () => {
    const problem = emergencyNumberProblem(number);
    if (problem) return setNumberError(problem);
    setBusy(true);
    setNumberError(null);
    try {
      // Somewhere else is saved as country null, so no country's crisis line is assumed.
      await saveSettings(other ? { country: null, emergency_number: number.trim() } : { emergency_number: number.trim() });
      setChoice(null);
      toast(`Emergency number saved: ${number.trim()}`);
    } catch (e) {
      setNumberError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Row title="Where you are">
        <p>Haven shows the right number to call when something sounds like an emergency. It lists only numbers it has checked; anywhere else, type yours below.</p>
        {list.error ? (
          <ErrorNote message={errorWords(list.error)} onRetry={list.reload} />
        ) : (
          <div className="set-inline">
            <Select
              aria-label="Country"
              value={selectValue}
              onChange={async (e) => {
                setCountryError(null);
                const c = countries.find((x) => x.country === e.target.value);
                if (!c) return;
                if (!c.emergency) {
                  // Somewhere else: nothing to save until they type their number.
                  setChoice("other");
                  setNumberError(null);
                  setTimeout(() => numberRef.current?.focus(), 0);
                  return;
                }
                try {
                  await saveSettings({ country: c.country, emergency_number: c.emergency });
                  setChoice(null);
                  setNumber(c.emergency);
                  toast(`Saved. Haven will show ${c.emergency} in an emergency.`);
                } catch (err) {
                  setCountryError(errorWords(toApiError(err)));
                }
              }}
            >
              {countries.map((c) => (
                <option key={c.country} value={c.country}>
                  {c.name}
                </option>
              ))}
            </Select>
          </div>
        )}
        {countryError ? <p className="field-hint field-hint-error" role="alert">{countryError}</p> : null}
      </Row>
      <Row title="Emergency number">
        {other ? <p>Type the number you would call for an ambulance where you live.</p> : null}
        <form
          className="set-inline"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            void saveNumber();
          }}
        >
          <TextInput
            ref={numberRef}
            aria-label="Emergency number"
            aria-invalid={numberError ? true : undefined}
            value={number}
            onChange={(e) => {
              setNumber(e.target.value);
              if (numberError) setNumberError(emergencyNumberProblem(e.target.value));
            }}
            className="input-short num"
            inputMode="tel"
          />
          <Button type="submit" size="sm" busy={busy} disabled={number.trim() === settings.emergency_number && !choice}>
            Save
          </Button>
        </form>
        {numberError ? <p className="field-hint field-hint-error" role="alert">{numberError}</p> : null}
        {!other && known?.crisis ? (
          <p className="soft small">
            For thoughts of self-harm, Haven shows {known.crisis}
            {known.crisis_name ? `, ${known.crisis_name}` : ""}.
          </p>
        ) : (
          <p className="soft small">For thoughts of self-harm, Haven shows this number too.</p>
        )}
      </Row>
    </>
  );
}

function Appearance() {
  const { settings, saveSettings } = useApp();
  const [zhTheme, setTheme] = useState(readZhTheme);
  const [cjkFont, setFont] = useState(readCjkFont);
  return (
    <>
    <Row title="中文主题与字体">
      <p>为界面选择适合中文阅读的字体与配色。这些偏好仅保存在此浏览器中。</p>
      <div className="zh-prefs">
        <div className="set-inline">
          <label htmlFor="zh-theme-select">配色主题</label>
          <Select
            id="zh-theme-select"
            aria-label="配色主题"
            value={zhTheme}
            onChange={(e) => {
              const v = e.target.value as typeof zhTheme;
              setZhTheme(v);
              setTheme(v);
            }}
          >
            {ZH_THEMES.map((t) => (
              <option key={t.value} value={t.value}>{t.label}</option>
            ))}
          </Select>
        </div>
        <label className="check">
          <input type="checkbox" checked={cjkFont} onChange={(e) => {
            setCjkFont(e.target.checked);
            setFont(e.target.checked);
          }} />
          <span>使用适合中文的字体（苹方 / 微软雅黑 / Noto）</span>
        </label>
      </div>
    </Row>
    <Row title="单位">
      <p>体重、身高和体温等身体测量值的显示方式。化验结果保留化验室使用的单位。</p>
      <Segmented
        label="单位"
        value={settings?.units ?? "metric"}
        onChange={(v) => void saveSettings({ units: v })}
        options={[
          { value: "us", label: "美制（磅、英尺、°F）" },
          { value: "metric", label: "公制（千克、厘米、°C）" },
        ]}
      />
    </Row>
    <Row title="浅色或深色">
      <p>除非你另行选择，Haven 会跟随你的 Mac。</p>
      <Segmented
        label="外观"
        value={settings?.appearance ?? "system"}
        onChange={(v) => void saveSettings({ appearance: v })}
        options={[
          { value: "system", label: "跟随 Mac" },
          { value: "light", label: "浅色" },
          { value: "dark", label: "深色" },
        ]}
      />
    </Row>
    </>
  );
}

function Passcodes() {
  const { members, settings, saveSettings, toast } = useApp();
  const minutes = settings?.profile_lock_minutes ?? 5;
  const [busy, setBusy] = useState(false);
  const change = async (interval: number) => {
    setBusy(true);
    try {
      await saveSettings({ profile_lock_minutes: interval });
      profileSessionChanged();
      toast("Lock time saved");
    } catch (e) {
      toast(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
    <Row title="Automatic lock" aside={
      <Select aria-label="Lock protected profiles after" value={minutes} disabled={busy || !settings}
        onChange={e => void change(Number(e.target.value))}>
        {[...new Set([1, 5, 15, 30, minutes])].sort((a, b) => a - b).map(n =>
          <option key={n} value={n}>{n === 1 ? "1 minute" : n + " minutes"}</option>)}
      </Select>
    }>
      <p>After this long without activity in Haven, profiles with a passcode lock in all windows.
        Save changes before stepping away. Unsaved edits and drafts close when profiles lock.</p>
      {members.some(m => m.locked && m.unlocked) &&
        <Button size="sm" icon="lock" onClick={lockProtectedProfiles}>Lock profiles now</Button>}
    </Row>
    <Row title="Profile passcodes">
      <p>
        A passcode hides a profile and any chats that used it. Older chats wait until all profiles are unlocked. All profiles use one vault. A Mac user who can authenticate can reset a passcode.
      </p>
      <ul className="set-people">
        {members.map((m) => (
          <li key={m.id}>
            <Avatar member={m} size={28} />
            <span>{m.name}</span>
            <span className="soft small">{m.locked ? (m.unlocked ? "Passcode on, open for now" : "Passcode on, locked") : "No passcode"}</span>
            <Button size="sm" variant="quiet" onClick={() => navigate(`/family/${m.id}`)}>
              {m.locked ? "Change" : "Add"}
            </Button>
          </li>
        ))}
      </ul>
    </Row>
    </>
  );
}

const LICENCES: [string, string][] = [
  ["Haven", "MIT licence"],
  ["Fraunces and Inter typefaces", "SIL Open Font License 1.1"],
  ["React", "MIT licence"],
  ["Python libraries", "Permissive licences (MIT, BSD, Apache 2.0); listed in docs/dependencies.md"],
  ["Health topic summaries", "MedlinePlus, National Library of Medicine (public domain)"],
  ["Medicine labels", "openFDA drug labels (public domain)"],
  ["Medicine names", "RxNorm, National Library of Medicine (public domain)"],
  ["Children's growth charts", "CDC growth charts (public domain)"],
  // China localisation: real, verifiable Chinese public health standards used as
  // references for the Chinese-language edition. Labelled as references, not as
  // the app's primary data source (which remains the sources listed above).
  ["China localisation", "Simplified Chinese interface, metric units and the 120 emergency number; Chinese names and examples adapted for users in China."],
  ["Chinese growth standard (reference)", "WS/T 423-2022 Growth Standard for Children Under 7, National Health Commission of China (public standard, effective 2023-03-01)."],
  ["Chinese medicine names (reference)", "Chinese Pharmacopoeia, Chinese Pharmacopoeia Commission (published by the National Medical Products Administration)."],
];

const LOINC_NOTICE =
  "This material contains content from LOINC (http://loinc.org). LOINC is copyright © Regenstrief Institute, Inc. and the Logical Observation Identifiers Names and Codes (LOINC) Committee and is available at no cost under the license at http://loinc.org/license. LOINC® is a registered United States trademark of Regenstrief Institute, Inc.";

function About() {
  const { status } = useApp();
  return (
    <>
      <div className="about-head">
        <span className="about-mark">
          MEDIKA<span className="wordmark-dot">.</span>
        </span>
        <p className="soft">Version {status.version}. Care begins at home.</p>
      </div>
      <Row title="Free and open source">
        <p>Haven is free for good, with no ads, no subscription and no account. Anyone can read how it works.</p>
        <Button size="sm" variant="quiet" icon="document" onClick={() => void openExternal("https://github.com/OjasMor/haven-health")}>
          See the source code
        </Button>
      </Row>
      <Row title="Not a medical device">
        <p>Haven gives health information to help you understand records and prepare for visits. It is not a doctor, does not diagnose, and can be wrong. In an emergency, call your local emergency number.</p>
      </Row>
      <Row title="Open-source licences">
        <details className="tech">
          <summary>Show the licences</summary>
        <dl className="licences">
          {LICENCES.map(([a, b]) => (
            <div key={a}>
              <dt>{a}</dt>
              <dd>{b}</dd>
            </div>
          ))}
        </dl>
        </details>
        <p className="soft small">The licences for Haven's downloaded parts are listed under Advanced.</p>
      </Row>
      <Row title="LOINC">
        <p className="small">{LOINC_NOTICE}</p>
      </Row>
    </>
  );
}

const STATE_WORDS: { [k: string]: string } = {
  missing: "Not downloaded",
  downloading: "Downloading",
  ready: "Downloaded",
  loading: "Starting",
  loaded: "In use",
  error: "Needs attention",
};

function ModelRow({ m, onChange }: { m: ModelStatus; onChange: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const act = async (f: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await f();
      onChange();
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="model-row">
      <div className="model-main">
        <strong>{levelName(m as Extra)}</strong>
        {(m as Extra).note ? <span className="soft small">{(m as Extra).note}</span> : null}
        <span className="soft small">
          {(m as Extra).label ? `${m.name}, ` : ""}
          {m.size_gb.toFixed(1)} GB
          {m.optional_followup ? ", optional" : ""}
        </span>
        {m.state === "downloading" ? <Progress value={m.progress} label={`Downloading ${m.name}`} /> : null}
        {m.message || error ? <span className="soft small">{error ?? m.message}</span> : null}
      </div>
      <span className={`model-state is-${m.state}`}>{STATE_WORDS[m.state] ?? m.state}</span>
      <div className="model-actions">
        {m.state === "missing" || m.state === "error" ? (
          <Button size="sm" busy={busy} icon="download" onClick={() => act(() => api.downloadModel(m.id))}>
            {m.progress > 0 ? "Resume" : "Download"}
          </Button>
        ) : m.state === "downloading" ? (
          <Button size="sm" variant="quiet" busy={busy} icon="pause" onClick={() => act(() => api.cancelModel(m.id))}>
            Pause
          </Button>
        ) : m.state === "ready" ? (
          <Button size="sm" variant="quiet" busy={busy} icon="trash" onClick={() => act(() => api.deleteModel(m.id))}>
            Delete
          </Button>
        ) : null}
      </div>
    </li>
  );
}

function GetReady() {
  const { download, models, refreshModels } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!download || download.state === "done") return null;
  const pct = Math.round(download.progress * 100);
  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      for (const id of download.ids) {
        const m = models.find((x) => x.id === id);
        if (m && (m.state === "missing" || m.state === "error")) await api.downloadModel(id);
      }
      await refreshModels();
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Row
      title="Getting Haven ready"
      aside={
        download.state === "downloading" ? undefined : (
          <Button variant="primary" icon="download" busy={busy} onClick={start}>
            {download.progress > 0 ? "Resume" : "Start the download"}
          </Button>
        )
      }
    >
      <p>
        {download.state === "downloading"
          ? `${pct}% of ${download.totalGb.toFixed(1)} GB. ${download.message ?? ""}`
          : `Haven needs ${download.totalGb.toFixed(1)} GB, downloaded once, to answer questions and read documents on this Mac.`}
      </p>
      {download.state === "downloading" || download.progress > 0 ? <Progress value={download.progress} label="Download progress" /> : null}
      {error ? <p className="field-hint field-hint-error">{error}</p> : null}
    </Row>
  );
}

/** Optional extras (the lighter fallback, the document reader): only ever on a click (L9). */
function Followups() {
  const { models, refreshModels, status } = useApp();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const list = models.filter((m) => m.optional_followup && m.state !== "ready" && m.state !== "loaded");
  // Only once Haven can answer: until then the main download is what matters.
  if (!status.ready || !list.length) return null;
  const act = async (id: string, f: () => Promise<unknown>) => {
    setBusy(id);
    setError(null);
    try {
      await f();
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(null);
      void refreshModels();
    }
  };
  return (
    <Row title="Optional extras">
      <p>Haven works well without these. Nothing downloads unless you choose it here.</p>
      <ul className="models">
        {list.map((m) => (
          <li key={m.id} className="model-row">
            <div className="model-main">
              <strong>{extraName(m)}</strong>
              {/* A level's note describes the level, not the fallback role; the reader's fits. */}
              {m.role === "clerk" && (m as Extra).note ? <span className="soft small">{(m as Extra).note}</span> : null}
              <span className="soft small">{m.message ?? sizeWords(m.size_gb)}</span>
              {m.state === "downloading" ? <Progress value={m.progress} label={`Downloading ${m.name}`} /> : null}
            </div>
            <span className={`model-state is-${m.state}`}>{m.state === "downloading" ? `${Math.round(m.progress * 100)}%` : STATE_WORDS[m.state]}</span>
            <div className="model-actions">
              {m.state === "downloading" ? (
                <Button size="sm" variant="quiet" icon="pause" busy={busy === m.id} onClick={() => act(m.id, () => api.cancelModel(m.id))}>
                  Pause
                </Button>
              ) : (
                <Button size="sm" icon="download" busy={busy === m.id} onClick={() => act(m.id, () => { clearNotNow(m.id); return api.startFollowups([m.id]); })}>
                  {m.progress > 0 ? "Resume" : "Download"}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {error ? <p className="field-hint field-hint-error">{error}</p> : null}
    </Row>
  );
}

/** Use the separate document reader for imports (L11): only once it is on this Mac. */
function DocumentReaderRow() {
  const { models, settings, saveSettings } = useApp();
  const reader = models.find((m) => m.role === "clerk") as Extra | undefined;
  if (!reader || !settings) return null;
  const here = reader.state === "ready" || reader.state === "loaded";
  return (
    <Row
      title="Reading documents"
      aside={
        <Switch
          label="Use the separate document reader"
          checked={here && settings.use_document_reader}
          disabled={!here}
          onChange={(v) => void saveSettings({ use_document_reader: v })}
        />
      }
    >
      <p>
        Haven's main helper reads scanned documents when you add them. You can have a separate reader do it instead
        {here ? "." : " once it is downloaded below."}
      </p>
      {reader.note ? <p className="soft small">{reader.note}</p> : null}
    </Row>
  );
}

function Advanced() {
  const { status, settings, saveSettings, models, refreshModels, toast } = useApp();
  const quality = settings?.doctor_model ?? "auto";
  const [qError, setQError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<Extra | null>(null);
  const [starting, setStarting] = useState(false);
  // Every level, names, notes and sizes from the server (L10), largest first.
  const doctors = (models as Extra[]).filter((m) => m.role === "doctor").sort((a, b) => b.size_gb - a.size_gb);
  // What Haven uses now: the loaded main model, else an installed recommended one.
  const inUse = doctors.find((m) => m.state === "loaded") ?? doctors.find((m) => m.recommended && m.state === "ready");
  const switched = doctors.find((m) => m.message && (m.state === "ready" || m.state === "loaded") && /memory|lighter/i.test(m.message));
  const choose = async (id: string) => {
    setQError(null);
    const m = doctors.find((x) => x.id === id);
    // Not on this Mac: ask first, nothing starts until "Download" (L9).
    if (id !== "auto" && m && (m.state === "missing" || m.state === "error")) {
      setConfirm(m);
      return;
    }
    setConfirm(null);
    if (id === quality) return;
    try {
      await saveSettings({ doctor_model: id === "auto" ? null : id });
      await refreshModels();
      // Say what happens next (QA: choosing another level said nothing).
      toast("Model preference saved. Haven will use it for the next question if it fits in memory.");
    } catch (e) {
      setQError(errorWords(toApiError(e)));
    }
  };
  const startLevel = async (m: Extra) => {
    setStarting(true);
    setQError(null);
    try {
      await api.downloadModel(m.id);
      setConfirm(null);
      await refreshModels();
      toast(`Downloading ${levelName(m)}. Choose it again once it has finished.`);
    } catch (e) {
      setQError(errorWords(toApiError(e)));
    } finally {
      setStarting(false);
    }
  };
  const leftGb = (m: Extra) => m.size_gb * (1 - (m.progress || 0));
  return (
    <>
      <Notice tone="calm" icon="info">
        These are technical choices most people never need. Haven picks sensible ones for this Mac.
      </Notice>
      <GetReady />
      <Followups />
      <Row title="Medical model">
        <p>This Mac has {status.memory_gb.toFixed(0)} GB of memory. Larger versions need more space and may take longer. More precision doesn’t guarantee a more accurate answer.</p>
        {switched ? (
          <Notice tone="discuss" icon="info">
            {switched.message}
          </Notice>
        ) : null}
        <div className="quality" role="radiogroup" aria-label="Medical model">
          {[{ id: "auto", label: "Automatic", note: "Haven chooses for this Mac." }, ...doctors.map((d) => ({ id: d.id, label: levelName(d), note: d.note ?? null }))].map((q) => {
            const m = doctors.find((x) => x.id === q.id);
            return (
              <button
                key={q.id}
                type="button"
                role="radio"
                aria-checked={quality === q.id}
                className={`quality-opt${quality === q.id ? " on" : ""}`}
                onClick={() => void choose(q.id)}
              >
                <strong>{q.label}</strong>
                {m && m.name !== q.label ? <span className="small">{m.name}</span> : null}
                {q.note ? <span className="soft small">{q.note}</span> : null}
                {m ? (
                  <span className="soft small">
                    {m.size_gb.toFixed(1)} GB, {inUse?.id === q.id ? "in use" : STATE_WORDS[m.state]?.toLowerCase()}
                  </span>
                ) : q.id === "auto" && inUse ? (
                  <span className="soft small">Using {levelName(inUse)} now</span>
                ) : null}
              </button>
            );
          })}
        </div>
        {confirm ? (
          <div className="quality-confirm" role="group" aria-label={`Download ${levelName(confirm)}`}>
            <p>
              This downloads {leftGb(confirm).toFixed(1)} GB.
            </p>
            <div className="quality-confirm-actions">
              <Button size="sm" variant="primary" icon="download" busy={starting} onClick={() => void startLevel(confirm)}>
                Download
              </Button>
              <Button size="sm" variant="quiet" disabled={starting} onClick={() => setConfirm(null)}>
                Cancel
              </Button>
            </div>
          </div>
        ) : null}
        {qError ? <p className="field-hint field-hint-error">{qError}</p> : null}
      </Row>
      <DocumentReaderRow />
      <Row title="Double-check answers" aside={<Switch label="Double-check answers" checked={settings?.second_look ?? true} onChange={(v) => void saveSettings({ second_look: v })} />}>
        <p>Ask the local model to look for possible mistakes after each answer. It can take longer and can miss errors. Basic number and medicine checks always run.</p>
      </Row>
      <Row title="Keep ready for">
        <p>How long Haven stays ready after a question. Longer means faster answers but more memory in use.</p>
        <Select
          aria-label="Keep ready for"
          value={String(settings?.keep_loaded_minutes ?? 30)}
          onChange={(e) => void saveSettings({ keep_loaded_minutes: Number(e.target.value) })}
        >
          <option value="5">5 minutes</option>
          <option value="15">15 minutes</option>
          <option value="30">30 minutes</option>
          <option value="60">1 hour</option>
          <option value="240">4 hours</option>
          <option value="1440">All day</option>
        </Select>
      </Row>
      <Row title="Models on this Mac">
        <p>The language models Haven runs locally with llama.cpp. Each is downloaded once from Hugging Face under its own licence.</p>
        {models.length ? (
          <ul className="models">
            {models.map((m) => (
              <ModelRow key={m.id} m={m} onChange={() => void refreshModels()} />
            ))}
          </ul>
        ) : (
          <p className="soft small">Haven could not list them just now.</p>
        )}
        <dl className="licences">
          <div>
            <dt>MedGemma 2</dt>
            <dd>Google Health AI Developer Foundations terms of use</dd>
          </div>
          <div>
            <dt>OpenMed add-ons</dt>
            <dd>Apache 2.0</dd>
          </div>
          <div>
            <dt>Qwen4</dt>
            <dd>Apache 2.0</dd>
          </div>
          <div>
            <dt>llama.cpp</dt>
            <dd>MIT licence</dd>
          </div>
        </dl>
      </Row>
    </>
  );
}

export function SettingsScreen({ route }: { route: Route }) {
  const section = route.path[1] ?? "privacy";
  const current = SECTIONS.find((s) => s.id === section) ?? SECTIONS[0]!;
  return (
    <div className="page settings">
      <PageHeader title="Settings" />
      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {SECTIONS.map((s) => (
            <a key={s.id} href={`#/settings/${s.id}`} className={s.id === current.id ? "on" : ""} aria-current={s.id === current.id ? "page" : undefined}>
              <Icon name={s.icon} size={17} />
              {s.label}
            </a>
          ))}
        </nav>
        <section className="settings-body" aria-labelledby="settings-title">
          <h2 id="settings-title" className="settings-title">
            {current.label}
          </h2>
          {current.id === "privacy" ? <Privacy /> : null}
          {current.id === "backup" ? <Backup /> : null}
          {current.id === "emergency" ? <Emergency /> : null}
          {current.id === "appearance" ? <Appearance /> : null}
          {current.id === "passcodes" ? <Passcodes /> : null}
          {current.id === "about" ? <About /> : null}
          {current.id === "advanced" ? <Advanced /> : null}
        </section>
      </div>
    </div>
  );
}

