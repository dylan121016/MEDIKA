import type { LabPoint } from "../api/types";
import { isDiscuss } from "../lib/format";
import { flagLabel } from "../lib/labs";

export function FlagMark({ point }: { point: LabPoint }) {
  const critical = point.flag?.startsWith("critical");
  return (
    <span className={`lab-mark ${critical ? "critical" : isDiscuss(point.flag) ? "flagged" : point.flag === "normal" ? "within" : ""}`}>
      <span aria-hidden="true" />{point.flag === "normal" && point.value === null ? "标记为正常" : flagLabel(point.flag)}
    </span>
  );
}
