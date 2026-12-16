import { describe, expect, it } from "vitest";
import { today, zhShortDate } from "../format";

function thisYearDate(month: number, day: number): string {
  return `${today().getFullYear()}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

describe("zhShortDate", () => {
  it("在同一年给出纯中文月日", () => {
    expect(zhShortDate(thisYearDate(12, 7))).toBe("12月7日");
    expect(zhShortDate(thisYearDate(1, 3))).toBe("1月3日");
  });

  it("跨年时带上年份", () => {
    expect(zhShortDate("2020-03-04")).toBe("2020年3月4日");
  });

  it("空值返回空串", () => {
    expect(zhShortDate(null)).toBe("");
    expect(zhShortDate(undefined)).toBe("");
  });
});
