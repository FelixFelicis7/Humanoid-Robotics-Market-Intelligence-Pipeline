# RAG evaluation — round v1

This document describes how the RAG app (`rag_app/`) was evaluated, what the results were, and which
settings and prompt changes they led to. Retrieval and generation are scored separately, so that a
wrong answer can be traced to the step that caused it.

**Status:** round v1 complete; settings and prompt v3 are in production (PR #10).
Automatic metrics are final. Human-graded metrics (fact coverage, citation accuracy, hallucination)
are **pending review** — see [Section 6.4](#64-human-graded-metrics-pending-review).

Related: [`design_decisions.md`](design_decisions.md) (ADR 11–13 for the RAG design),
[`extraction_evaluation.md`](extraction_evaluation.md) (AI extraction),
[`prompt_issues.md`](prompt_issues.md).

---

## 1. Scope

| In scope | Out of scope |
|---|---|
| Retrieval: does the vector search return the documents that answer the question? | Quality of the silver translation step (only observed through its effect on answers) |
| Generation: does the answer use the sources correctly, refuse when it should, and cite? | Genie (Text-to-SQL), evaluated separately |
| Choice of retrieval settings and system prompt | Latency, cost per question, UI |

---

## 2. Environment

The data was frozen for the whole round; the Databricks Job was not run.
Full snapshot and change log: [`datasets/eval/rag/env_snapshot.md`](../datasets/eval/rag/env_snapshot.md).

| Item | Value |
|---|---|
| Documents | 74 in the manifest (13 Chinese); 69 judged relevant and indexed |
| Chunks | 157 (`silver.doc_chunks`, 512 tokens, overlap 64, chunking v1) |
| Index | Vector Search Delta Sync, endpoint `humanoid_vs_endpoint` (STANDARD) |
| Embedding model | `databricks-gte-large-en` (Chinese sources are translated to English in silver) |
| LLM | `databricks-gpt-oss-120b`, temperature 0 |
| Code at start | `main` @ `1c9f780` |
| Evaluation period | 2026-11-15 to 2026-11-29 |

---

## 3. Method

### 3.1 Question set

[`datasets/eval/rag/questions.csv`](../datasets/eval/rag/questions.csv): 34 English questions in
8 categories. Questions were written from the source documents, not from RAG answers, so the set
does not favour what the system already answers well. Each question lists:

- `expected_doc_ids` — documents that must be retrieved (they carry the answer);
- `acceptable_doc_ids` — documents that are also relevant (a repeat or part of the answer); finding
  one is not wrong, missing one is not penalised;
- `key_facts` — the facts a correct answer must contain;
- `should_refuse` — whether the correct answer is "not found";
- `filters` — sidebar filters applied when asking.

| Category | n | What it tests |
|---|---|---|
| `single_fact` | 8 | One fact from one document |
| `multi_doc` | 5 | Answers spread over several documents (crowding at small k) |
| `same_event` | 3 | One event reported by two sources |
| `multi_company` | 3 | One article naming many companies |
| `zh_source` | 4 | Answers from Chinese sources (translation) |
| `refuse` | 4 | No answer in the index: unknown company, undisclosed detail, non-indexed document, future date |
| `filtered` | 3 | Company type, year and source type filters |
| `role_list` | 4 | Complete lists of companies in one role (added after a manual test, see 7.3) |

Questions 1–30 were used from the start; Q31–Q34 were added on 2026-11-28.

### 3.2 Two separate evaluations

| | Retrieval | Generation |
|---|---|---|
| Script | `run_retrieval.py` | `run_generation.py` |
| Calls the LLM | No | Yes (`answer_question`, the same function the API uses) |
| Scoring | Automatic, against `expected_doc_ids` | Automatic (refusals, truncation) + human grading |
| Cost / time | Seconds, no LLM calls | One LLM call per question |

Retrieval is searched once per question and query type (30 candidates); every configuration and k is
then cut from that pool locally, so 20 combinations need only two searches per question. Raw pools are
saved (`retrieval_*_raw.jsonl`) so they can be re-scored without searching again.

All result files are in [`datasets/eval/rag/results/`](../datasets/eval/rag/results/) and are never
overwritten (the file name carries the run time).

---

## 4. Metrics

**Retrieval** — computed per document, not per chunk (the k chunks are turned into a list of distinct
documents):

| Metric | Definition |
|---|---|
| hit@k | 1 if at least one expected or acceptable document is in the top k |
| recall@k | Share of the **expected** documents in the top k |
| MRR | 1 / rank of the first expected or acceptable document in the 30-candidate pool |

Refusal questions have no expected documents and are not scored (26 scored questions in this run).

**Generation:**

| Metric | Definition | How |
|---|---|---|
| Over-refusal | Answerable questions that got "not found" | Automatic |
| Correct refusal | `refuse` questions answered with "not found" or "not disclosed", without invented content | Automatic + check of Q25 |
| Cut off | Answers with `finish_reason = length` | Automatic |
| Role-list names | Names from `key_facts` present in the answer (Q31–Q34) | Automatic string match, checked by hand |
| Fact coverage | Share of `key_facts` in the answer | Human |
| Citation correct | Each cited claim is supported by the cited document (Y / Partial / N) | Human |
| Hallucination | A number, company, date or claim not in the sources | Human |

---

## 5. Retrieval results

Run `retrieval_20261127_1314`, 26 scored questions.

| Config | Query type | Max chunks per doc | hit@5 | recall@3 | recall@5 | recall@10 | recall@15 | MRR |
|---|---|---|---|---|---|---|---|---|
| A (old default) | ANN | none | 0.92 | 0.65 | 0.82 | 0.96 | 0.98 | 0.80 |
| B_cap1 | ANN | 1 | 0.96 | 0.77 | 0.89 | **0.98** | 0.98 | 0.80 |
| **B_cap2 (chosen)** | ANN | 2 | 0.92 | 0.69 | 0.82 | 0.97 | 0.98 | 0.80 |
| C | HYBRID | none | 1.00 | 0.75 | 0.88 | 0.93 | 0.95 | **0.87** |
| C_cap2 | HYBRID | 2 | 1.00 | 0.80 | 0.89 | 0.94 | 0.95 | 0.87 |

By category (recall):

| Config | multi_doc @10 | zh_source @5 | all other categories @10 |
|---|---|---|---|
| A | 0.81 | 0.42 | 1.00 |
| B_cap1 | 0.88 | 0.75 | 1.00 |
| B_cap2 | 0.83 | 0.42 | 1.00 |
| C | 0.62 | 1.00 | 1.00 |

Findings:

- **k = 10 is the knee.** Recall rises 0.82 → 0.96 from k 5 to 10 and only +0.02 to k 15.
  The old default (k 5) missed documents on broad questions.
- **A cap of 1 chunk per document gives the best recall**, because one long document can no longer fill
  several places. A cap of 2 is almost identical to no cap: with 157 chunks over 69 documents
  (≈ 2.3 per document) it rarely applies.
- **Hybrid search ranks names and numbers better** (MRR 0.87; Chinese-source questions recall@5 1.00)
  but **hurts broad questions** (multi_doc recall@10 0.81 → 0.62): keyword overlap pulls up documents
  that share words with the question and pushes out other relevant ones.
- **"List all X" questions are a RAG limitation, not a setting problem.** Q09 (which tier-1 suppliers
  partnered with or invested in humanoid robot makers; 8 pairings) reaches recall@10 of only
  0.125–0.375 across all configurations. Vector search returns the passages most similar to the
  question; it cannot return every document that meets a condition. Such questions belong to Genie
  (SQL over the gold bridge tables).
- **Filters are applied before ranking.** A narrow filter can return fewer than k chunks
  (Q30, `source_type = filing`: 8 chunks from one document) — expected behaviour.

Retrieval alone pointed to ANN, k 10, cap 1. Generation changed the cap (6.1).

---

## 6. Generation results

All runs use ANN and k 10. Correct refusals were 4/4 in every full run (three with the fixed
"not found" sentence; Q25 states that the number was not disclosed, which counts as correct).

| Run | Prompt | Cap | Output limit | Questions | Over-refusal | Cut off | Notes |
|---|---|---|---|---|---|---|---|
| `20261127_1433` | v1 | 1 | 1,500 | 30 | 4/26 (Q05, Q07, Q23, Q28) | – | |
| `20261127_1454_cap2` | v1 | 2 | 1,500 | 30 | 3/26 (Q05, Q18, Q23) | – | Baseline |
| `20261128_1202_v2` | v2 | 2 | 1,500 | 30 | 1/26 (Q23) | – | |
| `20261128_1302_v2_rolelist` | v2 | 2 | 1,500 | Q31–Q34 | 0/4 | – | Role-list names 20/25 |
| `20261128_1306_v3` | v3 | 2 | 1,500 | 34 | 2/30 (Q23, Q29) | – | Q10 incomplete; reruns cut off / empty |
| `20261129_1248_v3_maxtok4000` | v3 | 2 | 4,000 | 34 | **1/30 (Q23)** | **0** | **Role-list names 25/25** |

("–": `finish_reason` was not recorded before the last run.)

### 6.1 Cap 1 vs cap 2

With cap 1 the LLM receives only the best-scoring chunk of each document. In Q05, Q07 and Q28 the
expected document was retrieved, but the sentence with the answer was in another chunk of the same
document, so the model (correctly) refused:

| Q | Document | Chunk sent | Answer in the source |
|---|---|---|---|
| Q05 | D0038 | C02 | "newly expanded Robot Park … Austin" (lead paragraph) |
| Q07 | D0040 | C02 | "At 66 lb. (29.9 kg), NEO is capable of lifting 154 lb." |
| Q28 | D0036 | C03 | "more than $300 million in multi-year orders" |

Cap 2 fixed Q07 and Q28 at almost the same retrieval recall (0.97 vs 0.98) and was chosen.
**The best setting by retrieval recall was not the best end-to-end** — document-level retrieval
metrics cannot see which chunk reaches the LLM.

### 6.2 Prompt versions

| | v1 | v2 | v3 |
|---|---|---|---|
| Over-refusal | 3/26 | 1/26 | 1/30 |
| Correct refusal | 4/4 | 4/4 | 4/4 |
| Role-list names (Q31–Q34) | – | 20/25 | 25/25 |

What changed in each version is described in Section 7.

### 6.3 Token use (final run)

`completion_tokens` (reasoning + answer): min 114 (Q24, a refusal), median 278, max 1,491 (Q10).
No answer was cut off at the 4,000 limit.

### 6.4 Human-graded metrics (pending review)

Fact coverage, citation accuracy and hallucination are graded by hand against the source documents.
A first pass for the v1 baseline (`generation_20261127_1454_cap2`) was drafted with Claude; it will be
reviewed by the author, and the final v3 run graded with the same rubric, before numbers are reported
here. The rubric is in the header of
[`run_generation.py`](../datasets/eval/rag/run_generation.py).

| Metric | v1 baseline | v3 final |
|---|---|---|
| Fact coverage | pending | pending |
| Citation correct (Y / Partial / N) | pending | pending |
| Hallucination | pending | pending |

---

## 7. What the evaluation found, and what changed

Each change was made because a run showed a specific failure, and was kept only if the next run
improved without breaking the refusal questions.

### 7.1 Top-k and cap (retrieval → generation)

- **Found:** k 5 missed documents on broad questions; cap 1 hid the chunk with the answer.
- **Changed:** k 5 → 10, at most 2 chunks per document.
- **Result:** recall@10 0.97; over-refusal 4/26 (cap 1) → 3/26 (cap 2).

### 7.2 All-or-nothing refusals and moved dates → prompt v2

- **Found:** for two-part questions the model refused the whole question when the sources answered only
  one part (Q05: it had "Robot Park" but not the size). Under cap 1, Q18 got a partial answer; with
  more context under cap 2 it refused — the rule "if the sources do not contain the answer, reply …"
  was applied all-or-nothing. Separately, multi-document answers moved facts to another year to fit the
  question (Q12 dated a September 2026 order "September 2025"; Q13 attributed a Q3 production start to
  the Q1 filing).
- **Changed:** answer the covered part and state which part the sources do not cover; use "not found"
  only when nothing is relevant. Take each date from its own source; do not move facts between periods.
  In code, an answer counts as a refusal only if it **starts** with the fixed sentence, so a partial
  answer is not discarded.
- **Result:** over-refusal 3/26 → 1/26; correct refusals still 4/4. Q05 → "Robot Park … the sources do
  not provide the size". Q13's dates were fixed; Q12 still shows a smaller date slip.

### 7.3 Metadata misled list answers → prompt v3

- **Found (manual test in Streamlit):** asked which investors took part in Apptronik's Series A, the
  answer named the two lead investors and dropped Google, although the source says "with
  participation from Google". The chunk was retrieved. Each source in the prompt carries a
  `Companies` line with each company's general type (ADR 11); Google is typed `technology_partner`.
  The prompt told the model to use only that line for company types, and it listed only companies
  typed `investor`. The question set had no question of this kind, so the evaluation could not catch it.
- **Changed:** added four `role_list` questions (Q31–Q34) where a company's type differs from its role
  in the deal. Prompt v3: the `Companies` line gives a company's general type, not its role in a
  particular deal; take roles from the text; for list questions include every company the text names in
  that role.
- **Result:** role-list names 20/25 → 25/25. Under v2, Q33 (NEURA's Series C) listed exactly the five
  companies typed `investor` and dropped all five others (Bosch, Schaeffler, Qualcomm, NVIDIA, Amazon);
  v3 lists all ten and does not add the companies named only as strategic partners.

### 7.4 Silent truncation → output limit 4,000

- **Found:** in the first v3 run Q10 (five funding rounds with size, lead and valuation) was incomplete;
  two reruns returned an answer cut off after the first bullet and an empty answer. gpt-oss is a
  reasoning model; reasoning and answer share `max_tokens` (1,500). The longest answer needs 1,491
  tokens, so small variations crossed the limit. The failure was silent: no error, `refused = N`.
- **Changed:** `max_tokens` 1,500 → 4,000 (`MAX_OUTPUT_TOKENS`, env `RAG_MAX_TOKENS`). `finish_reason`
  and `completion_tokens` are recorded in the answer and the eval output. An empty answer raises
  `GenerationError` (the API returns 502 with a user-facing message); an answer cut off mid-way gets an
  "answer may be incomplete" note.
- **Result:** 0 cut-off answers in the final run. The limit is a ceiling, not a cost: the other
  questions use 114–1,452 tokens either way.

### 7.5 Run-to-run variation

Temperature is 0, but answers still vary between runs. Q29 was refused once under v2 and once under
v3 and answered correctly in other runs; Q18 flipped between a partial answer and a refusal. Close
calls were therefore checked with repeat runs (`*_rerun*` files) before a prompt change was judged.

---

## 8. Final configuration

| Setting | Value | Based on |
|---|---|---|
| Query type | ANN (vector only) | Hybrid hurts broad questions (5) |
| top_k | 10 | Knee of the recall curve (5) |
| Max chunks per document | 2 (candidate pool 30) | End-to-end over-refusal (6.1) |
| System prompt | v3 | 6.2, 7.2, 7.3 |
| LLM output limit | 4,000 tokens | 7.4 |
| Temperature | 0 | — |

Defaults live in `rag_app/rag.py`; the API and the Streamlit slider use them.
Older prompt versions are kept in `PROMPTS` so earlier runs can be repeated.

---

## 9. Known issues and limitations

| Issue | Example | Where it must be fixed |
|---|---|---|
| Chinese amounts in 亿 translated as billions | Leshan order 1.508亿元 (150.8 million) answered as "1.508 billion yuan" (Q12, Q22) | Silver translation step |
| Company names mistranslated | Unitree → "USTech" (Q23, over-refusal); 觅亿（上海） → "Beijing Trillion Automotive" (Q12) | Silver translation step (name glossary) |
| Wrong citation | Q18: "UBTech leads revenue rankings" is in D0052 but cited to D0005, with an invented reason | Open; prompt or citation check |
| "List all X" questions incomplete | Q09 recall@10 ≤ 0.375 | By design → Genie |

Limitations of the evaluation itself:

- 34 questions; 3–5 per category, so one question moves a category average by 0.2–0.33.
- Questions and first-pass grades were drafted with an LLM and reviewed by one person.
- Generation results vary between runs (7.5); most figures come from a single run per configuration.
- The corpus is small (69 documents); results may not hold for a much larger index.

---

## 10. Next steps

1. Complete human grading (v1 baseline and v3 final) and fill in 6.4.
2. Fix the silver translation (units for 万 / 亿, company-name glossary), re-run the Job, then run
   round v2 of this evaluation with a new snapshot.
3. Evaluate Genie on the same kind of questions, including Q09, to confirm the split between Genie
   (counts, complete lists) and RAG (explanations with sources).

---

## 11. How to reproduce

From the repo root, with a Databricks CLI profile (`databricks auth login`):

```bash
# Retrieval: all five configurations, no LLM calls
uv run python datasets/eval/rag/run_retrieval.py --config all

# Generation with the current defaults (ANN, k 10, cap 2, prompt v3)
uv run python datasets/eval/rag/run_generation.py --tag mytag

# Earlier settings, e.g. the v1 baseline
uv run python datasets/eval/rag/run_generation.py --prompt-version v1 --tag v1_rerun

# Repeat a few questions to check stability
uv run python datasets/eval/rag/run_generation.py --only Q10,Q29 --tag rerun
```

Results depend on the frozen data in Section 2; after the Job has run again, numbers will differ.
