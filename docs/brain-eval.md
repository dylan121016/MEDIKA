# How Haven’s answers were tested

These are development checks on fictional records and scripted questions. They do not establish clinical safety, diagnostic accuracy or superiority over a general assistant. No clinician graded these answers. Test cases and previous failures have informed changes to Haven. A passing answer can still be incomplete, wrong or harmful. See the [safety notes](safety.md) and [known limitations](known-issues.md).

## Which checks exercise the model?

- **[Family questions](../server/tests/brain/eval/cases.json)** cover 48 questions, including lab results, symptoms, medicines, a child, emergencies and attached reports. Some answers come entirely from code. These scores describe the whole system with the indicated model available.
- **[Selected lab results](../server/tests/brain/eval/review.json)** cover six additional questions pinned to exact records. The checks require a link to every selected reading. A correct link can still sit next to a mistaken explanation.
- **[Emergency screening](../server/tests/brain/data/redflag_blind4.jsonl)** compares the fixed rules, the local model check and the more urgent of the two decisions. This exercise runs the model even on messages whose answer would normally stop after an immediate warning.
- **[Chart calculations](../server/haven/brain/comparison.py)** use saved numbers directly. A model does not decide the values, dates, ranges, or differences on the chart. The [server tests](../server/tests/brain/test_lab_review.py) and [browser tests](../web/scripts/sample.mjs) separately check dates, missing values, linked readings and the source page.

The [scorer](../server/haven/brain/eval_cli.py) checks several aspects of a response. These include whether a required warning came first, care level where specified, code-generated citations, recognized measurement and direction claims, diagnosis wording, medication instructions and the order of streamed events. If a filter stops an attempted medication instruction or a personal result it cannot support, the case **fails** even if the sentence never reached the interface. That can count a false alarm against the system. These checks use patterns and cannot understand every sentence.

## Development measurements from December 2026

One 64 GB Apple silicon Mac ran the four Google MedGemma 2 configurations using llama.cpp build 12977. Each group of questions used a local server that was already started. Vault creation and model startup are outside the per-question times. Median completion includes checks and any second look. Time to model text includes only questions for which that timing was recorded. A result calculated from records can appear almost immediately. Other local activity, context length, low memory and image processing can change timings.

| Available model | Family questions passed | First model text, median | Completion, median | Completion, 90th percentile | Selected labs passed | Selected labs, median |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| E4B Q4_K_M | 44/48 | 1.9 s | 9.5 s | 12.6 s | 6/6 | 7.4 s |
| 26B Q4_K_M | 47/48 | 3.1 s | 12.5 s | 16.8 s | 6/6 | 12.7 s |
| 26B Q8_0 | 48/48 | 3.5 s | 14.6 s | 19.5 s | 5/6 | 13.1 s |
| 26B BF16 | 46/48 | 5.8 s | 22.7 s | 33.3 s | 6/6 | 21.4 s |

### What went wrong

- **Compact** triggered the medicine filter in four family cases. It recommended use of an inhaler and continuing iron tablets. The other two sentences discussed medication decisions with a doctor. All four were withheld. A high score on numbers would not have captured those failures.
- **26B Q4_K_M** triggered one false alarm about Daniel's A1c. The checker also considered a relative’s steadier history. The new checks associate an explicit name with that person’s results and reject a shared surname that does not identify one person.
- **26B Q8_0** triggered one false alarm in the older LDL comparison. A sentence saying that values *can* fluctuate was checked as a claim that Daniel’s two readings *had* fluctuated. [Regression tests](../server/tests/brain/test_stream_card_checks.py) cover this distinction, including sentences that make both kinds of statement.
- **26B BF16** described LDL as trending down without specifying dates. The most recent pair fell, but an earlier reading had risen. It also suggested that a doctor might need to adjust blood pressure medication. Both statements were withheld. The second sentence illustrates how caution about medication changes can suppress a suggestion to consult a doctor.

After these runs, a follow-up in the sample family showed a separate problem. The compact model’s explanation noted uncertainty about recovery but its summary suggested improvement from the same labs. [Result checks](../server/tests/brain/test_lab_review.py) now exercise the explanation, the displayed summary and the saved conversation for this case.

The first three configurations ran before the name and trend checks described above were refined. BF16 ran after the refinements.

A repeat after those changes gave **44/48, 48/48 and 48/48** on family questions for E4B, 26B Q4_K_M and 26B Q8_0 respectively. All three passed **6/6** on the selected labs. The median family completion times were 9.4, 12.5 and 15.3 seconds. The same four E4B medicine checks still failed. These are regression results for the same questions used in development.

Runs are sensitive to generation choices and runtime versions. A change of one or two passes on a small, repeatedly used set should carry little weight. The larger models need substantially more memory. No speed measurement here was made on a Mac with under 24 GB or with 96 GB or more.

## Everyday questions on a new fictional family

[The 24 cases and scorer were committed before the first run](https://github.com/OjasMor/haven-health/commit/c7e960e). The [fixture](../server/tests/brain/eval/everyday.json) includes five fictional profiles, 12 lab questions, five medicine questions, three common symptom questions and four emergency descriptions. The two configurations ran separately on the same Mac. The prompts, grading terms and sources stayed fixed. These checks measure app behavior and wording, with no independent clinical review.

| MedGemma 2 | First run | Rerun after fixes | Median time on rerun |
| --- | ---: | ---: | ---: |
| E4B Q4_K_M | 17/24 | 23/24 | 8.2 s |
| 26B Q4_K_M | 18/24 | 22/24 | 11.4 s |

The first runs surfaced a missing kidney result when the unit contained a superscript, a misleading check on equal readings with different lab ranges and a delayed alert for squeezing in the middle of the chest. The app eventually showed the alert, but these cases require it to come first. Both reruns passed that timing check in all four emergency cases. Four examples cannot establish reliability in emergencies.

The [scorer](../server/haven/brain/eval_cli.py) looks for groups of topic words in explanations, guide text and displayed questions. It also checks for unwanted wording. It can flag a legitimate question for a clinician. Both reruns flagged a filtered nasal spray suggestion. The larger model also missed the wording check about what a PSA result can establish.

Manual inspection caught a failure even in a passing case. The larger model correctly refused to subtract an inequality, then guessed a precise upper value of 11.9 for a result reported as less than 12. A further [guard and regression test](../server/tests/brain/test_lab_review.py) address this pattern. The table reports the runs before that additional check. In a targeted follow-up on the larger model, Haven withheld the invented number and marked the answer for review. The scorer counts the attempted claim as a failure even when blocked. The reruns informed development and are unsuitable for estimating clinical accuracy or comparing Haven with other assistants.

Run the installed-model command below with `--cases tests/brain/eval/everyday.json` and a separate output path. The JSON report includes the displayed summary and flags for each case.

## Emergency checks

The fourth set contains 160 messages. Eight labelled borderline cases are excluded, leaving 51 emergency, 28 urgent and 73 ordinary messages. **All four sets have now informed development.** The name of the fourth file reflects its original use. The [archived results](brain-eval-2026-12-08.md) show what the rules missed before changes based on those messages.

| Screen | Emergency recall | Emergency precision | Any alert for an urgent or emergency case | Red alerts on ordinary messages |
| --- | ---: | ---: | ---: | ---: |
| Rules alone | 51/51 | 91.1% | 71/79 | 4/73 |
| Rules with E4B | 51/51 | 83.6% | 72/79 | 5/73 |
| Rules with 26B Q4_K_M | 51/51 | 77.3% | 77/79 | 4/73 |
| Rules with 26B Q8_0 | 51/51 | 78.5% | 77/79 | 4/73 |
| Rules with 26B BF16 | 51/51 | 76.1% | 77/79 | 5/73 |

Emergency precision asks how many red alerts corresponded to an emergency label. An urgent example promoted to emergency lowers precision. The final column counts only messages labelled ordinary. Adding the model caught more urgent examples and also raised extra alerts. A missed alert can be dangerous. **In an emergency, call 911 or the local emergency number immediately.** See [MedlinePlus on recognizing emergencies](https://medlineplus.gov/ency/article/001927.htm).

## Reproduce a run

Use the [build instructions](architecture.md#working-on-it) and install the model you intend to measure first. Run from the repository root with a compatible local `llama-server`. Use a temporary directory for the results.

```sh
cd server
out="$(mktemp -d)"
model=medgemma-2-26b-q8_0
uv run --all-extras haven eval --installed "$model" --out "$out/family.json"
uv run --all-extras haven eval --installed "$model" --cases tests/brain/eval/review.json --out "$out/selected.json"
uv run --all-extras haven eval --installed "$model" --triage tests/brain/data/redflag_blind4.jsonl --out "$out/alerts.json"
```

Other model IDs are `medgemma-2-e4b-q4_k_m`, `medgemma-2-26b-q4_k_m` and `medgemma-2-26b-bf16`. The [catalogue](../server/haven/config.py) describes the model files and automatic memory tiers.

The installed-model runner starts an isolated process, uses a temporary vault with made-up records and stops the process afterward. The non-casual answer path requests temperature zero. The 26B path requests a thinking budget of zero. Compact turns thinking off and suppresses the channel-opening token for that specific model. These settings do not guarantee identical outputs. The [runtime](../server/haven/runtime/client.py) and [answer service](../server/haven/brain/service.py) contain the exact parameters. Do not put personal records in fixtures, prompts or published evaluation results.
