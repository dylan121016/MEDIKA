// @vitest-environment happy-dom
import { afterEach, expect, it, vi } from "vitest";
import { parseHash } from "../../lib/router";
import { fakeServer, mount, STATUS } from "../../test/harness";
import { SettingsScreen } from "../Settings";
import { Welcome } from "../Welcome";

afterEach(() => vi.unstubAllGlobals());

it.each([
  ["keychain", true, "login Keychain", "Encrypted on your Mac"],
  ["file", true, "Anyone with a copy of the folder", "beside this vault"],
  [null, false, "unencrypted", "fictional data only"],
] as const)("describes actual protection for %s", async (key_store, encrypted, expected, intro) => {
  fakeServer([], () => undefined);
  const state = { ...STATUS, vault: { key_store, encrypted, filevault: null } };
  const settings = await mount(<SettingsScreen route={parseHash("#/settings/privacy")} />, state);
  expect(settings.el.textContent).toContain(expected);
  if (key_store !== "keychain") expect(settings.el.textContent).not.toContain("login Keychain");
  const welcome = await mount(<Welcome onDone={() => {}} />, { ...state, consent_accepted: false });
  expect(welcome.el.textContent).toContain(intro);
});
