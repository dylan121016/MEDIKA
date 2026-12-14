// Fictional records rendered entirely on this page. Never create sample
// people, import files or send questions from a preview.
import { useState } from "react";
import type { LabPoint } from "../api/types";
import { longDate } from "../lib/format";
import { measured } from "../lib/labs";
import { TrendChart } from "./Charts";
import { FlagMark } from "./FlagMark";
import { IconButton } from "./ui";

const dates = ["2024-03-29", "2024-07-02", "2024-11-05", "2025-03-12", "2025-06-17", "2025-10-09"];
const examples = [
  {
    key: "Ferritin", name: "Ferritin", what: "A measure of the body’s iron stores.",
    unit: "ng/mL", values: [28, 23, 19, 12, 24, 38], low: 15, high: 150,
    question: "How do my other iron tests and blood count affect what this result means?",
  },
  {
    key: "A1c", name: "Hemoglobin A1c", what: "Average blood sugar over the past two to three months.",
    unit: "%", values: [5.3, 5.5, 5.6, 5.9, 5.8, 5.7], low: 4.8, high: 5.6,
    question: "How does my A1c fit with my daily glucose readings?",
  },
  {
    key: "LDL", name: "LDL cholesterol", what: "A form of cholesterol that can build up in artery walls.",
    unit: "mg/dL", values: [122, 136, 128, 117, 102, 96], low: 0, high: 99,
    question: "What cholesterol goal makes sense for me and my family history?",
  },
];

export function LabExample() {
  const [test, setTest] = useState(examples[0]!);
  const [index, setIndex] = useState(dates.length - 1);
  const points: LabPoint[] = test.values.map((value, i) => ({
    date: dates[i]!, value,
    flag: value < test.low ? "low" : value > test.high ? "high" : "normal",
  }));
  const current = points[index]!;
  return (
    <section className="lab-example" aria-label="Fictional lab results">
      <div className="example-choices">
        <span>Try a sample</span>
        <div className="review-options" role="group" aria-label="Sample test">
          {examples.map(t => <button type="button" key={t.key} aria-pressed={t === test}
            onClick={() => { setTest(t); setIndex(dates.length - 1); }}>{t.key}</button>)}
        </div>
      </div>
      <div className="reading-title" aria-live="polite">
        <div>
          <h2>{test.name}</h2>
          <span className="soft small">{longDate(current.date)}</span>
        </div>
        <div>
          <strong className="num">{measured(current, test.unit)}</strong>
          <FlagMark point={current} />
        </div>
      </div>
      <p>{test.what}</p>
      <TrendChart key={test.key} points={points.slice(0, index + 1)} unit={test.unit}
        title={test.name} height={158} />
      <div className="example-history">
        <span>Sample range {test.low}–{test.high}{test.unit === "%" ? "" : " "}{test.unit}</span>
        <div>
          <IconButton icon="chevronLeft" label="Previous sample reading" onClick={() => setIndex(index - 1)} disabled={!index} />
          <span className="num">{index + 1} / {dates.length}</span>
          <IconButton icon="chevronRight" label="Next sample reading" onClick={() => setIndex(index + 1)} disabled={index === dates.length - 1} />
        </div>
      </div>
      <div className="example-question">
        <strong>For your next visit</strong>
        <p>{test.question}</p>
      </div>
    </section>
  );
}
