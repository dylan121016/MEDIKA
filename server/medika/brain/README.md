# medika/brain

**Owner:** brain builder. Also owns `medika/knowledge/`, `api/ask.py`, `api/visits.py`,
`tests/brain/`.

`build_brain(vault, models, specialists) -> MEDIKABrain` (contracts.Brain). Cheap to build:
nothing is loaded until the first question.

| File | What it does |
|---|---|
| `redflags.py` | The emergency screen: deterministic, runs before any model; negation, past tense, hypotheticals, idioms, typos, age from text or profile; `emergency` / `urgent`; numbers by country (911/988 in the US). |
| `triage.py` | The model backstop: one fast JSON question to the doctor model before any answer text; a yes shows the matching rule's code-written card. |
| `context.py` | The facts brief: member, conditions, medicines, allergies, results with code-computed flags, ranges and trends, documents matching the question; short aliases (R1, M1) for citations; locked members left out. |
| `tools.py` | `search_records`, `get_lab_history`, `get_record`, `lookup_reference`, `calculate`, and `lookup_medicine` (FDA labels via the specialists) when installed. Scope is bound by the server. |
| `prompts.py` | Plain prompts: two sections, possibilities with for/against, care level, questions for the doctor, the card; rules on diagnosis, medicines, emergencies, children/pregnancy/older adults. |
| `intent.py` | Question type in code: symptom, result, medicine, general, image, casual. |
| `stream.py` | Turns model text into screen text: strips the card fence, maps citations, normalises headings, holds back partial fences and citations, and replaces any medicine instruction sentence. |
| `card.py` | Parses and repairs the answer card; care never below the red-flag floor; `call` set in code. |
| `checks.py` | Deterministic number, direction ("131 is below 100") and diagnosis-wording checks. |
| `service.py` | `MEDIKABrain`: `answer`, `explain`, `visit_brief`, `suggestions`, second look, titles, memory. |
| `brief.py` | Visit brief written by code (model adds summary and questions only) and its print HTML. |
| `suggest.py` | Suggested questions for Today from real records, no model call. |
| `eval_cli.py` | `medika eval`: scripted family questions against a real model, and red-flag sets with and without the model backstop. |

Measured results: `docs/brain-eval.md`.
