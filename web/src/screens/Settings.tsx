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
import { translate } from "../lib/i18n";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { navigate, type Route } from "../lib/router";
import { clearPrivateViews } from "../lib/privacy";
import { lockProtectedProfiles, profileSessionChanged } from "../lib/profileSession";
import { hasShell, openExternal, revealInFinder } from "../lib/shell";
import { readCjkFont, readZhTheme, setCjkFont, setZhTheme, ZH_THEMES } from "../lib/zhPreferences";

const SECTIONS: { id: string; label: string; icon: IconName }[] = [
  { id: "privacy", label: "隐私", icon: "lock" },
  { id: "backup", label: "备份与恢复", icon: "disk" },
  { id: "emergency", label: "紧急电话号码", icon: "phone" },
  { id: "appearance", label: "外观", icon: "sun" },
  { id: "passcodes", label: "档案密码", icon: "people" },
  { id: "about", label: "关于 MEDIKA", icon: "leaf" },
  { id: "advanced", label: "高级", icon: "settings" },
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

/** "~/Library/Application Support/MEDIKA", shortened in the middle when long. */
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
  const path = v.path ?? "~/Library/Application Support/MEDIKA";
  const recordsBytes = u ? u.db_bytes + u.files_bytes : 0;
  return (
    <>
      <Row title="你的私密记录">
        <ul className="set-checks">
          <Check ok>无需 MEDIKA 账号或云存储，保险库保存在这台 Mac 上。</Check>
          <Check ok>记录读取和回答均在本机完成，只有下载模型时才联网。</Check>
          <Check ok>不含任何分析或追踪。</Check>
          <Check ok>临时本地连接可让你接收选定的 Apple Health 读数或扫描页面，或将就诊报告发送到 iPhone。每次传输都需要你批准。</Check>
          <Check ok>来源链接在浏览器中打开。导出、打印或保存的副本不在保险库内。</Check>
          {u ? (
            <Check ok={u.outbound_since_launch === 0 ? true : null}>
              {u.outbound_since_launch === 0
                ? "自 MEDIKA 打开以来没有模型下载连接。"
                : `自 MEDIKA 打开以来，模型下载程序已建立 ${u.outbound_since_launch} 个连接。`}
            </Check>
          ) : null}
          <Check ok={v.encrypted && v.key_store !== "file"}>
            {!v.encrypted ? "此开发保险库未加密，请仅使用虚构数据。"
              : v.key_store === "keychain" ? "你的记录已加密，密钥保存在 Mac 登录钥匙串中。"
              : v.key_store === "file" ? "你的记录已加密，但密钥保存在数据库旁。任何取得该文件夹的人都能读取。"
              : v.key_store === "temporary" ? "此临时保险库已加密，密钥保存在内存中。"
              : "你的记录已加密。"}
          </Check>
          <Check ok={v.filevault}>
            {v.filevault === true ? "FileVault 已开启，整块磁盘均已加密。" : v.filevault === false ? "FileVault 未开启。请在「系统设置 → 隐私与安全性」中开启，以保护本机所有内容。" : "MEDIKA 无法判断 FileVault 是否开启。"}
          </Check>
        </ul>
        {u?.listening.length ? (
          <details className="tech">
            <summary>技术详情</summary>
            <p className="soft small">
              保险库接口监听 {u.listening.join("、")}。只有这台 Mac 能访问这些地址。iPhone 接收端是独立的，仅在你开始配对时才会打开。
            </p>
          </details>
        ) : null}
      </Row>
      <Row
        title="记录的存储位置"
        aside={
          v.path && hasShell() ? (
            <Button size="sm" icon="records" onClick={() => revealInFinder(v.path!)}>
              在访达中显示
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
              <dt>你的记录</dt>
              <dd className="num">
                {`${u.records.toLocaleString("en-US")} 记录 and ${u.files.toLocaleString("en-US")} ${u.files === 1 ? "file" : "files"}, ${bytesLabel(recordsBytes)}`}
              </dd>
            </div>
            <div>
              <dt>MEDIKA 离线工作所需的条件</dt>
              <dd className="num">{bytesLabel(u.models_bytes)}</dd>
            </div>
          </dl>
        ) : usage.error ? (
          <p className="soft small">{errorWords(usage.error)}</p>
        ) : null}
        {u && u.models_bytes > 0 ? (
          <p className="soft small">
            要释放空间，请删除你不再使用的版本 <a href="#/settings/advanced">高级</a>。你的记录不受影响。
          </p>
        ) : null}
      </Row>
    </>
  );
}

/** "Choose a backup", then its passphrase. Used in Settings and at first run. */
export function RestoreBackup({ label = "选择备份", variant = "secondary" }: { label?: string; variant?: "secondary" | "quiet" }) {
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
        title="恢复此备份？"
        footer={
          <>
            <Button variant="quiet" onClick={close}>
              取消
            </Button>
            <Button type="submit" form="restore-form" variant="primary" disabled={!pass} busy={busy}>
              用备份替换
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
              setError(ae.code === "wrong_passphrase" ? "该密码短语无法打开此备份。" : errorWords(ae));
            } finally {
              setBusy(false);
            }
          }}
        >
          <p>
            MEDIKA 中的所有内容都将被替换为 <strong>{file?.name}</strong>该备份创建之后添加的记录将会丢失。
          </p>
          <Field label="备份的密码短语">{(id) => <TextInput id={id} type="password" value={pass} onChange={(e) => setPass(e.target.value)} data-autofocus />}</Field>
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
    if (pass !== pass2) return setPassError("两次输入的密码短语不一致。");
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
      toast(hasShell() ? "备份已保存。请将口令存放在安全的地方。" : "备份已保存到下载文件夹。请将密码短语妥善保管。");
    } catch (e) {
      setPassError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <p className="soft small">在备份、替换或清除你的加密库之前， <a href="#/family">在家人中解锁所有档案</a>，包括任何已从列表中移除的人。</p>
      <Row title="创建备份" aside={<Button icon="download" onClick={() => setMaking(true)}>创建备份</Button>}>
        <p>一个包含所有记录、文档和笔记的文件，用你设置的口令加密。请把它保存在安全的地方，比如外接硬盘。只要你有这个口令，就能在任何装有 MEDIKA 的 Mac 上使用它。</p>
      </Row>
      <Row
        title="从备份恢复"
        aside={<RestoreBackup />}
      >
        <p>用备份内容替换 MEDIKA 中现有的内容。</p>
      </Row>
      <Row title="清除全部" aside={<Button variant="danger" onClick={() => setErase(true)}>清除全部</Button>}>
        <p>删除这台 Mac 上的所有记录、文档和笔记，也可选择一并删除 MEDIKA 的下载内容。此操作无法撤销。如果以后还可能用到，请先备份。</p>
      </Row>
      {error ? <Notice>{error}</Notice> : null}

      <Dialog
        open={making}
        onClose={() => setMaking(false)}
        title="设置密码短语"
        description={<p>备份已用它加密锁定。MEDIKA 无法为您找回，请把它记下来，并与备份分开保存。</p>}
        footer={
          <>
            <Button variant="quiet" onClick={() => setMaking(false)}>
              取消
            </Button>
            <Button variant="primary" busy={busy} onClick={backup}>
              创建备份
            </Button>
          </>
        }
      >
        <div className="stack">
          <Field label="Passphrase" hint="至少 8 个字符，几个不相关的词组合效果较好。">
            {(id, d) => <TextInput id={id} aria-describedby={d} type="password" value={pass} onChange={(e) => setPass(e.target.value)} data-autofocus />}
          </Field>
          <Field label="再次输入">{(id) => <TextInput id={id} type="password" value={pass2} onChange={(e) => setPass2(e.target.value)} />}</Field>
          {passError ? <p className="field-hint field-hint-error" role="alert">{passError}</p> : null}
        </div>
      </Dialog>

      <Dialog
        open={erase}
        onClose={() => {
          setErase(false);
          setTyped("");
        }}
        title="删除 MEDIKA 中的所有内容？"
        footer={
          <>
            <Button variant="quiet" onClick={() => setErase(false)}>
              保留全部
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
              清除全部
            </Button>
          </>
        }
      >
        <div className="stack">
          <p>所有人员、记录、文档、对话和就诊信息都将从这台 Mac 上删除，且无法撤销。</p>
          <label className="check">
            <input type="checkbox" checked={eraseModels} onChange={(e) => setEraseModels(e.target.checked)} />
            <span>同时删除 MEDIKA 的下载文件。再次使用 MEDIKA 时需要重新下载。</span>
          </label>
          <Field label="确认请输入 erase">{(id) => <TextInput id={id} value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" data-autofocus />}</Field>
        </div>
      </Dialog>
    </>
  );
}

/** The same rule as the server: digits, maybe a leading + and spaces or dashes. */
export function emergencyNumberProblem(n: string): string | null {
  const v = n.trim();
  if (!v) return "输入你会拨打的急救电话。";
  if (!/^\+?[0-9][0-9 -]*$/.test(v)) return "仅使用数字，例如 120 或 110。";
  const digits = v.replace(/\D/g, "").length;
  if (digits < 2) return "急救号码至少有 2 位数字，例如 120 或 112。";
  if (digits > 15) return "这比任何电话号码都长。最多输入 15 位数字。";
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
  if (!settings) return <ErrorNote message="暂时无法打开设置。" />;
  const countries = list.data ?? [];
  // Older servers may not list China yet; keep the China option available.
  if (countries.length && !countries.some((c) => c.country === "CN")) {
    countries.unshift({ country: "CN", name: "中国", emergency: "120", crisis: "120", crisis_name: "急救电话" });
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
      toast(`紧急电话号码 saved: ${number.trim()}`);
    } catch (e) {
      setNumberError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Row title="你所在的地区">
        <p>当情况听起来像急症时，MEDIKA 会显示应拨打的号码。这里只列出已核对过的号码；其他地区请在下方自行填写。</p>
        {list.error ? (
          <ErrorNote message={errorWords(list.error)} onRetry={list.reload} />
        ) : (
          <div className="set-inline">
            <Select
              aria-label="国家/地区"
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
                  toast(`已保存。紧急情况下 MEDIKA 将显示 ${c.emergency}。`);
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
      <Row title="紧急电话号码">
        {other ? <p>输入你所在地拨打救护车的电话号码。</p> : null}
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
            aria-label="紧急电话号码"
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
            保存
          </Button>
        </form>
        {numberError ? <p className="field-hint field-hint-error" role="alert">{numberError}</p> : null}
        {!other && known?.crisis ? (
          <p className="soft small">
            若有自伤念头，MEDIKA 也会显示 {known.crisis}
            {known.crisis_name ? `（${translate(known.crisis_name)}）` : ""}。
          </p>
        ) : (
          <p className="soft small">若有自伤念头，MEDIKA 也会显示这个号码。</p>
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
      <p>除非你另行选择，MEDIKA 会跟随你的 Mac。</p>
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
      toast("锁定时间已保存");
    } catch (e) {
      toast(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
    <Row title="自动锁定" aside={
      <Select aria-label="锁定受保护档案的时限" value={minutes} disabled={busy || !settings}
        onChange={e => void change(Number(e.target.value))}>
        {[...new Set([1, 5, 15, 30, minutes])].sort((a, b) => a - b).map(n =>
          <option key={n} value={n}>{n} 分钟</option>)}
      </Select>
    }>
      <p>在 MEDIKA 中闲置达到此时间后，设有密码的档案会在所有窗口中锁定。
        离开前请保存更改。档案锁定时，未保存的编辑和草稿将被关闭。</p>
      {members.some(m => m.locked && m.unlocked) &&
        <Button size="sm" icon="lock" onClick={lockProtectedProfiles}>立即锁定档案</Button>}
    </Row>
    <Row title="档案密码">
      <p>
        密码会隐藏某个档案以及使用过它的所有对话。较早的对话要等所有档案解锁后才会显示。所有档案共用一个保险库。能通过身份验证的 Mac 用户可以重置密码。
      </p>
      <ul className="set-people">
        {members.map((m) => (
          <li key={m.id}>
            <Avatar member={m} size={28} />
            <span>{m.name}</span>
            <span className="soft small">{m.locked ? (m.unlocked ? "密码已启用，当前未锁定" : "密码已启用，已锁定") : "无密码"}</span>
            <Button size="sm" variant="quiet" onClick={() => navigate(`/family/${m.id}`)}>
              {m.locked ? "修改" : "添加"}
            </Button>
          </li>
        ))}
      </ul>
    </Row>
    </>
  );
}

const LICENCES: [string, string][] = [
  ["Haven", "MIT 许可"],
  ["Fraunces 与 Inter 字体", "SIL Open Font License 1.1"],
  ["React", "MIT 许可"],
  ["Python 库", "Permissive licences (MIT, BSD, Apache 2.0); listed in docs/dependencies.md"],
  ["健康主题摘要", "MedlinePlus, National Library of Medicine (public domain)"],
  ["药品说明书", "openFDA drug labels (public domain)"],
  ["药品名称", "RxNorm, National Library of Medicine (public domain)"],
  ["儿童生长曲线", "CDC growth charts (public domain)"],
  ["中国儿童生长标准（参考）", "WS/T 423—2022《7 岁以下儿童生长标准》，国家卫生健康委员会发布（公开标准，2023 年 3 月 1 日起施行）。"],
  ["中国药品名称（参考）", "《中国药典》，国家药典委员会编纂（国家药品监督管理局颁布）。"],
];

const LOINC_NOTICE =
  "本材料包含来自 LOINC（http://loinc.org）的内容。LOINC 的版权归 Regenstrief Institute, Inc. 及“逻辑观察标识符名称与编码（LOINC）委员会”所有，并依据 http://loinc.org/license 的许可免费提供。LOINC® 是 Regenstrief Institute, Inc. 在美国注册的商标。";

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
      <Row title="免费开源">
        <p>MEDIKA 永久免费，没有广告、没有订阅，也不需要账号。任何人都可以查看它的工作原理。</p>
        <Button size="sm" variant="quiet" icon="document" onClick={() => void openExternal("https://github.com/dylan121016/MEDIKA")}>
          查看源代码
        </Button>
      </Row>
      <Row title="非医疗设备">
        <p>MEDIKA 提供健康信息，帮助你理解医疗记录并为就诊做准备。它不是医生，不做诊断，也可能出错。遇紧急情况，请拨打当地急救电话。</p>
      </Row>
      <Row title="开源许可">
        <details className="tech">
          <summary>查看许可</summary>
        <dl className="licences">
          {LICENCES.map(([a, b]) => (
            <div key={a}>
              <dt>{a}</dt>
              <dd>{b}</dd>
            </div>
          ))}
        </dl>
        </details>
        <p className="soft small">MEDIKA 下载组件的许可协议列在“高级”下。</p>
      </Row>
      <Row title="LOINC">
        <p className="small">{LOINC_NOTICE}</p>
      </Row>
    </>
  );
}

const STATE_WORDS: { [k: string]: string } = {
  missing: "未下载",
  downloading: "正在下载",
  ready: "已下载",
  loading: "启动中",
  loaded: "使用中",
  error: "需要处理",
};

// 状态词的中文写法。这里是模板拼接的独立文本节点，i18n 的整句匹配覆盖不到，
// 因此在源码里直接给中文，保证模型卡片全中文。
function stateZh(state: string): string {
  return ({
    missing: "未下载",
    downloading: "下载中",
    ready: "已下载",
    loading: "启动中",
    loaded: "使用中",
    error: "需要留意",
  } as Record<string, string>)[state] ?? STATE_WORDS[state] ?? state;
}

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
          {(m as Extra).label ? `${m.name}，` : ""}
          {m.size_gb.toFixed(1)} GB
          {m.optional_followup ? "，可选" : ""}
        </span>
        {m.state === "downloading" ? <Progress value={m.progress} label={`正在下载 ${m.name}`} /> : null}
        {m.message || error ? <span className="soft small">{error ?? m.message}</span> : null}
      </div>
      <span className={`model-state is-${m.state}`}>{STATE_WORDS[m.state] ?? m.state}</span>
      <div className="model-actions">
        {m.state === "missing" || m.state === "error" ? (
          <Button size="sm" busy={busy} icon="download" onClick={() => act(() => api.downloadModel(m.id))}>
            {m.progress > 0 ? "继续" : "下载"}
          </Button>
        ) : m.state === "downloading" ? (
          <Button size="sm" variant="quiet" busy={busy} icon="pause" onClick={() => act(() => api.cancelModel(m.id))}>
            暂停
          </Button>
        ) : m.state === "ready" ? (
          <Button size="sm" variant="quiet" busy={busy} icon="trash" onClick={() => act(() => api.deleteModel(m.id))}>
            删除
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
      title="正在准备 MEDIKA"
      aside={
        download.state === "downloading" ? undefined : (
          <Button variant="primary" icon="download" busy={busy} onClick={start}>
            {download.progress > 0 ? "继续" : "开始下载"}
          </Button>
        )
      }
    >
      <p>
        {download.state === "downloading"
          ? `已下载 ${pct}%，共 ${download.totalGb.toFixed(1)} GB。${download.message ?? ""}`
          : `MEDIKA 需要 ${download.totalGb.toFixed(1)} GB（只需下载一次），才能在这台 Mac 上回答问题、阅读文档。`}
      </p>
      {download.state === "downloading" || download.progress > 0 ? <Progress value={download.progress} label="下载进度" /> : null}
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
    <Row title="可选组件">
      <p>没有这些，MEDIKA 也能正常运行。除非你在此选择，否则不会下载任何内容。</p>
      <ul className="models">
        {list.map((m) => (
          <li key={m.id} className="model-row">
            <div className="model-main">
              <strong>{extraName(m)}</strong>
              {/* A level's note describes the level, not the fallback role; the reader's fits. */}
              {m.role === "clerk" && (m as Extra).note ? <span className="soft small">{(m as Extra).note}</span> : null}
              <span className="soft small">{m.message ?? sizeWords(m.size_gb)}</span>
              {m.state === "downloading" ? <Progress value={m.progress} label={`正在下载 ${m.name}`} /> : null}
            </div>
            <span className={`model-state is-${m.state}`}>{m.state === "downloading" ? `${Math.round(m.progress * 100)}%` : STATE_WORDS[m.state]}</span>
            <div className="model-actions">
              {m.state === "downloading" ? (
                <Button size="sm" variant="quiet" icon="pause" busy={busy === m.id} onClick={() => act(m.id, () => api.cancelModel(m.id))}>
                  暂停
                </Button>
              ) : (
                <Button size="sm" icon="download" busy={busy === m.id} onClick={() => act(m.id, () => { clearNotNow(m.id); return api.startFollowups([m.id]); })}>
                  {m.progress > 0 ? "继续" : "下载"}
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
      title="读取文档"
      aside={
        <Switch
          label="使用独立文档阅读器"
          checked={here && settings.use_document_reader}
          disabled={!here}
          onChange={(v) => void saveSettings({ use_document_reader: v })}
        />
      }
    >
      <p>
        MEDIKA 的主程序会在你添加扫描文档时读取它们。你也可以让独立的读取器来处理
        {here ? "。" : "，需在下方下载完成后才能使用。"}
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
      toast("模型偏好已保存。只要内存允许，MEDIKA 下次提问就会使用它。");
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
      toast(`正在下载 ${levelName(m)}. Choose it again once it has finished.`);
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
        这些是大多数人用不到的技术选项。MEDIKA 会为这台 Mac 选择合理的默认设置。
      </Notice>
      <GetReady />
      <Followups />
      <Row title="医疗模型">
        <p>这台 Mac 有 {status.memory_gb.toFixed(0)} GB 内存。更大的版本需要更多磁盘空间，下载也可能更久。精度更高并不保证回答一定更准确。</p>
        {switched ? (
          <Notice tone="discuss" icon="info">
            {switched.message}
          </Notice>
        ) : null}
        <div className="quality" role="radiogroup" aria-label="医疗模型">
          {[{ id: "auto", label: "自动", note: "MEDIKA 会为这台 Mac 自动选择。" }, ...doctors.map((d) => ({ id: d.id, label: levelName(d), note: d.note ?? null }))].map((q) => {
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
                    {m.size_gb.toFixed(1)} GB，{inUse?.id === q.id ? "使用中" : stateZh(m.state)}
                  </span>
                ) : q.id === "auto" && inUse ? (
                  <span className="soft small">当前使用{levelName(inUse)}，正在运行</span>
                ) : null}
              </button>
            );
          })}
        </div>
        {confirm ? (
          <div className="quality-confirm" role="group" aria-label={`下载 ${levelName(confirm)}`}>
            <p>
              This downloads {leftGb(confirm).toFixed(1)} GB.
            </p>
            <div className="quality-confirm-actions">
              <Button size="sm" variant="primary" icon="download" busy={starting} onClick={() => void startLevel(confirm)}>
                下载
              </Button>
              <Button size="sm" variant="quiet" disabled={starting} onClick={() => setConfirm(null)}>
                取消
              </Button>
            </div>
          </div>
        ) : null}
        {qError ? <p className="field-hint field-hint-error">{qError}</p> : null}
      </Row>
      <DocumentReaderRow />
      <Row title="复核回答" aside={<Switch label="复核回答" checked={settings?.second_look ?? true} onChange={(v) => void saveSettings({ second_look: v })} />}>
        <p>让本地模型在每次回答后检查可能的错误。这可能会更耗时，而且可能漏掉错误。基本的数字和药物检查始终会运行。</p>
      </Row>
      <Row title="保持就绪时长">
        <p>提问后 MEDIKA 保持就绪的时长。时间越长，回答越快，但占用内存越多。</p>
        <Select
          aria-label="保持就绪时长"
          value={String(settings?.keep_loaded_minutes ?? 30)}
          onChange={(e) => void saveSettings({ keep_loaded_minutes: Number(e.target.value) })}
        >
          <option value="5">5 分钟</option>
          <option value="15">15 分钟</option>
          <option value="30">30 分钟</option>
          <option value="60">1 小时</option>
          <option value="240">4 小时</option>
          <option value="1440">全天</option>
        </Select>
      </Row>
      <Row title="本机上的模型">
        <p>MEDIKA 通过 llama.cpp 在本机运行的语言模型。每个模型都从 Hugging Face 下载一次，并遵循各自的许可协议。</p>
        {models.length ? (
          <ul className="models">
            {models.map((m) => (
              <ModelRow key={m.id} m={m} onChange={() => void refreshModels()} />
            ))}
          </ul>
        ) : (
          <p className="soft small">MEDIKA 暂时无法列出这些。</p>
        )}
        <dl className="licences">
          <div>
            <dt>MedGemma 2</dt>
            <dd>Google Health AI Developer Foundations 使用条款</dd>
          </div>
          <div>
            <dt>OpenMed 插件</dt>
            <dd>Apache 2.0</dd>
          </div>
          <div>
            <dt>Qwen4</dt>
            <dd>Apache 2.0</dd>
          </div>
          <div>
            <dt>llama.cpp</dt>
            <dd>MIT 许可</dd>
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
      <PageHeader title="设置" />
      <div className="settings-layout">
        <nav className="settings-nav" aria-label="设置分类">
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

