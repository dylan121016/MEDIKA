// 设置页里由服务端动态生成的英文（模型适配说明、大小+状态）必须翻成中文，
// 且不能被宽泛的 ^For (.+)$ 规则误译成「对象：」。
import { describe, it, expect } from "vitest";
import { translate } from "../i18n";

describe("设置页动态英文翻译", () => {
  it("模型适配说明翻成中文，而不是「对象：」", () => {
    const pairs: [string, string][] = [
      ["For Macs with less than 24 GB. Takes about 6 GB of disk space.", "适用于内存低于 24 GB 的 Mac，约占 6 GB 磁盘空间。"],
      ["For Macs with 24 to 47 GB. Takes about 17 GB of disk space.", "适用于内存 24 至 47 GB 的 Mac，约占 17 GB 磁盘空间。"],
      ["For Macs with 48 GB or more. Takes about 28 GB of disk space.", "适用于内存 48 GB 或以上的 Mac，约占 28 GB 磁盘空间。"],
      ["Too large for this Mac's memory.", "这台 Mac 的内存不足以运行。"],
    ];
    for (const [src, zh] of pairs) {
      const out = translate(src);
      expect(out).toBe(zh);
      expect(out).not.toContain("对象：");
    }
  });

  it("模型大小 + 状态翻成中文", () => {
    const pairs: [string, string][] = [
      ["17.2 GB, not downloaded", "17.2 GB，未下载"],
      ["27.7 GB, not downloaded", "27.7 GB，未下载"],
      ["6.2 GB, in use", "6.2 GB，使用中"],
      ["51.7 GB, downloaded", "51.7 GB，已下载"],
    ];
    for (const [src, zh] of pairs) expect(translate(src)).toBe(zh);
  });

  it("模型档位名称翻成中文", () => {
    for (const [src, zh] of [["Standard", "标准"], ["Lighter", "精简"], ["Small", "小型"]]) {
      expect(translate(src)).toBe(zh);
    }
  });

  it("AI 回答与运行时报错翻成中文", () => {
    const pairs: [string, string][] = [
      ["Nothing in your records is about this yet.", "你的记录里目前还没有与此相关的内容。"],
      ["Nothing in 迪伦 records is about this yet.", "迪伦的记录里目前还没有与此相关的内容。"],
      ["MEDIKA needs to finish installing. Please run the installer again.", "MEDIKA 还需要完成安装，请重新运行安装程序。"],
      ["MEDIKA had trouble getting ready. Please try again in a moment.", "MEDIKA 启动时遇到问题，请稍后再试。"],
    ];
    for (const [src, zh] of pairs) expect(translate(src)).toBe(zh);
  });
});
