# Humanoid Robotics Market Intelligence Pipeline

[![dbt CI](https://github.com/FelixFelicis7/Humanoid-Robotics-Market-Intelligence-Pipeline/actions/workflows/dbt-ci.yml/badge.svg)](https://github.com/FelixFelicis7/Humanoid-Robotics-Market-Intelligence-Pipeline/actions/workflows/dbt-ci.yml)
[![cd](https://github.com/FelixFelicis7/Humanoid-Robotics-Market-Intelligence-Pipeline/actions/workflows/cd.yml/badge.svg)](https://github.com/FelixFelicis7/Humanoid-Robotics-Market-Intelligence-Pipeline/actions/workflows/cd.yml)

A Databricks data engineering pipeline that turns public news, press releases, and filings about the humanoid robotics industry into structured, queryable, AI-ready market intelligence.

## Demo


https://github.com/user-attachments/assets/c82e9f4d-6c54-46b1-bc24-269ccee944b8



**RAG app demo:** cited answers with source passages, filters, partial answers, refusals, and answers from Chinese sources. Details in [RAG app](#2-ai-on-data--using-ai-to-answer-questions-with-data).

## Overview

Public announcements about humanoid robotics (funding rounds, partnerships, product launches, production plans, policy moves) arrive as unstructured text scattered across news sites, press releases, and filings. This pipeline ingests that text, uses AI to turn it into structured events, and organizes it into a Gold-layer star schema so both humans (BI/SQL) and AI (Genie Text-to-SQL and a RAG app) can query it reliably.

It follows the medallion architecture on Databricks / Unity Catalog, in catalog `humanoid_robotics`:

```
Bronze (raw)  →  Silver (cleaned + AI-extracted)  →  Gold (star schema)
```

| Layer | What happens | Key tables |
|---|---|---|
| **Bronze** | Batch-ingest raw CSV seeds, raw document text, and a manifest describing each document. Full overwrite, no transformation. | `bronze.company_seed`, `bronze.company_other`, `bronze.company_alias`, `bronze.documents`, `bronze.manifest` |
| **Silver** | Clean text, translate, classify relevance, and run AI extraction into structured events; resolve company names against a master list. | `silver.documents_clean`, `silver.documents_relevance`, `silver.documents_extractions`, `silver.events_extracted`, `silver.event_companies`, `silver.company` |
| **Gold** | Star schema: one fact table of de-duplicated events, dimensions, and bridge tables for the many-to-many relationships. | `gold.fct_events`, `gold.dim_date`, `gold.dim_source`, `gold.dim_company`, `gold.dim_technology`, `gold.bridge_event_company`, `gold.bridge_event_technology`, `gold.bridge_event_source` |

## What makes this project different: AI applied at two levels

Most DE pipelines either skip AI entirely or only use it as a chatbot layer on top of finished tables. This project treats AI as a first-class citizen on **both** sides of the pipeline — and the job of the DE layer is to make that connection work.

### 1. AI *in* Data — using AI to process data (implemented, Silver layer)

Four Databricks SQL AI functions do the heavy lifting of turning free text into structured rows:

- **`ai_translate`** — translates non-English (`zh`) titles, publishers, and body text to English before anything downstream touches them. Results are stored append-only in `silver.document_translations` (`scripts/silver/sql/03a_silver_document_translations.sql`), so each document is translated once; `scripts/silver/03_silver_documents.ipynb` joins them.
- **`ai_classify`** — classifies each cleaned article as `about_humanoid_robots` / `not_about_humanoid_robots`, so only relevant documents reach the expensive extraction step (dbt incremental model [`dbt/models/silver/documents_relevance.sql`](dbt/models/silver/documents_relevance.sql)).
- **`ai_query`** (the core step) — runs `databricks-gpt-oss-120b` against each relevant document with a strict JSON schema (`responseFormat`), extracting 0–many events per article: type, status, date, companies and their role, technology areas, amount/currency, region, and a verbatim evidence quote (dbt incremental model [`dbt/models/silver/documents_extractions.sql`](dbt/models/silver/documents_extractions.sql)). Results are append-only, so already-extracted documents are skipped.
- **`from_json`** — parses the AI's structured JSON output back into typed columns (`dbt/models/silver/v_extractions_parsed.sql`) feeding `silver.document_summaries` and `silver.events_extracted`.

### 2. AI *on* Data — using AI to answer questions with data

The Gold star schema exists so AI can query it accurately, not just so humans can:

- **Column & table metadata** (shipped) — every Gold table and column has a `COMMENT`, so Catalog Explorer, Genie, and any LLM reading the schema know exactly what each field means and which enum values are valid.
- **Unity Catalog Metric Views** (shipped) — `gold.mv_event_metrics` / `gold.mv_event_company_metrics` define pre-aggregated, semantically unambiguous measures (event count, funding amount by currency, etc.) over `fct_events`, so Genie/Text-to-SQL answers business questions with the *right* aggregation instead of guessing a `GROUP BY`.
- **Business rules** (shipped) — [`docs/business_rules.md`](docs/business_rules.md) is the single source of truth for how every business concept and metric is defined and where it's enforced; [`docs/data_dictionary.md`](docs/data_dictionary.md) and [`docs/prompt_issues.md`](docs/prompt_issues.md) back it with a full schema reference and a running log of known extraction edge cases.
- **Genie Text-to-SQL** (Genie space built; evaluation next) — [`genie/instructions.md`](genie/instructions.md) translates the business rules into the prose a Genie space needs (terminology, counting/currency rules, known limitations to disclose) — comments and metric views describe *what* the data is, this describes *how to interpret it correctly*.
- **RAG app** (shipped and evaluated) — [`rag_app/`](rag_app/) answers qualitative questions (what happened, what a deal includes) from the original text. Relevant documents are split into 512-token chunks (`silver.doc_chunks`, with company metadata copied onto every chunk) and synced into a Vector Search index (`databricks-gte-large-en` embeddings). A question retrieves the 10 closest chunks, at most 2 per document, and `databricks-gpt-oss-120b` answers from those chunks only, with a source for every sentence. Citations are checked in code, so every source shown is a retrieved document; when the sources cover only part of a question, the answer says so, and when they don't cover it at all, the app says it couldn't find it. FastAPI backend and Streamlit UI, run locally. Evaluated on 34 questions with retrieval and generation scored separately: recall@10 = 0.97 with the chosen settings, and wrong refusals cut from 3 to 1 across three prompt versions while every unanswerable question is still refused — see [`docs/rag_evaluation.md`](docs/rag_evaluation.md).

Each question goes to the tool that can answer it reliably: Genie for counts, rankings, totals and complete lists over the star schema; RAG for questions whose answer is in the text, with sources.

The throughline: **DE's role in an AI-native stack isn't just "move data" — it's making sure AI can use that data to answer questions *correctly*.** Clean, well-described, semantically consistent Gold tables, explicit business rules, and Genie instructions are what make the AI-on-data half possible at all.

## Star Schema (Gold Layer)

```mermaid
erDiagram
    FCT_EVENTS }o--|| DIM_DATE : "event_date"
    FCT_EVENTS }o--|| DIM_SOURCE : "primary_source_doc_id"
    FCT_EVENTS ||--o{ BRIDGE_EVENT_COMPANY : "event_id"
    BRIDGE_EVENT_COMPANY }o--|| DIM_COMPANY : "company_id"
    FCT_EVENTS ||--o{ BRIDGE_EVENT_TECHNOLOGY : "event_id"
    BRIDGE_EVENT_TECHNOLOGY }o--|| DIM_TECHNOLOGY : "technology_id"
    FCT_EVENTS ||--o{ BRIDGE_EVENT_SOURCE : "event_id"
    BRIDGE_EVENT_SOURCE }o--|| DIM_SOURCE : "doc_id"

    FCT_EVENTS {
        string event_id PK
        string event_type
        date event_date FK
        boolean date_is_publish_date
        double amount
        string currency
        string region
        string evidence_quote
        string primary_source_doc_id FK
        int source_count
    }
    DIM_DATE {
        date date PK
        int year
        int quarter
        int month
        string year_month
        string year_quarter
    }
    DIM_SOURCE {
        string doc_id PK
        string title
        string publisher
        string source_type
        string language
        date publish_date
        string url
        string primary_company
        string summary_en
        int event_count
    }
    DIM_COMPANY {
        string company_id PK
        string company_name
        string company_name_zh
        string company_type
        string country
        string region
    }
    DIM_TECHNOLOGY {
        string technology_id PK
        string technology_name
        int sort_order
        string description
    }
    BRIDGE_EVENT_COMPANY {
        string event_id FK
        string company_id FK
        string role
    }
    BRIDGE_EVENT_TECHNOLOGY {
        string event_id FK
        string technology_id FK
    }
    BRIDGE_EVENT_SOURCE {
        string event_id FK
        string doc_id FK
        boolean is_primary_source
    }
```

**Fact**: `fct_events` — one row per de-duplicated event. **Dimensions**: `dim_date`, `dim_source`, `dim_company`, `dim_technology`. **Bridges**: because one event can involve several companies (with different roles), relate to several technology areas, and be reported by several documents, those relationships are modeled as many-to-many bridge tables rather than flattened onto the fact row.

PK/FK constraints are declared by dbt post-hooks ([`dbt/macros/constraints.sql`](dbt/macros/constraints.sql)) — informational rather than enforced, but visible in Catalog Explorer and used by Genie to understand how the tables relate.

## Data quality

Data quality is tested with dbt in every Job run and on every pull request (CI). Generic tests in `dbt/models/*/schema.yml` check keys, not-null columns, allowed values and references between the bridge tables, `fct_events` and the dimensions. Singular tests in [`dbt/tests/`](dbt/tests/) check business rules — for example, every AI extraction has a result or an error, every extracted company is matched to the company list, every event has a source, and every `funding` event has at least one company with role `target` or `issuer`.

## Orchestration and CI/CD

```
pull request ─► CI: dbt build + tests ─► merge to main ─► CD: bundle deploy to prod ─► Databricks Job
```

- **Databricks Job as code.** The pipeline is one Databricks Job defined in [`resources/humanoid_pipeline.job.yml`](resources/humanoid_pipeline.job.yml) and deployed with Databricks Asset Bundles ([`databricks.yml`](databricks.yml), targets `dev` and `prod`). Its 11 tasks run bronze ingestion → translation → `dbt build` (Silver AI extraction, Gold star schema and tests) → metric views and text chunking → vector index sync. Failures and runs longer than 15 minutes send an email alert.
- **CI** ([`.github/workflows/dbt-ci.yml`](.github/workflows/dbt-ci.yml)). Every pull request to `main` runs `dbt build` (all models and tests) in separate `ci_silver` / `ci_gold` schemas; the check must pass before a pull request can be merged. To keep CI from calling the LLM again, the AI tables in `ci_silver` start as shallow clones of production, so documents that production already processed are skipped; if a pull request changes the extraction prompt, at most 5 documents are sent to the AI per run.
- **CD** ([`.github/workflows/cd.yml`](.github/workflows/cd.yml)). Every merge to `main` validates the bundle and deploys the Job to the `prod` target. Deploying updates the Job definition only; the Job is run after new documents are uploaded.
- **Incremental AI steps.** Translation, relevance classification and extraction results are stored append-only, so each document is sent to the AI once; re-running the Job makes no new AI calls for documents already processed.

<!-- Screenshots to add: docs/images/ci_checks.png (pull request checks), docs/images/job_run_graph.png (Job run graph) -->

## Repository structure

```
.github/workflows/   dbt-ci.yml (CI on pull requests), cd.yml (deploy on merge to main)
databricks.yml       Asset Bundle definition (targets dev, prod)
resources/           Databricks Job definition (humanoid_pipeline.job.yml)
dbt/                 dbt project: Silver AI-extraction models, Gold star schema, tests
scripts/
├── bronze/   raw ingestion (company seeds, documents, manifest)
├── silver/   cleaning, translation, company lists, text chunking (Job tasks outside dbt) and the original pre-dbt notebooks
├── gold/     metric view DDL (sql/metric_views.sql) and the original pre-dbt notebooks
└── rag/      Vector Search index creation and sync
rag_app/      RAG app: retrieval, prompt, FastAPI API, Streamlit UI
docs/
├── business_rules.md     single source of truth for business definitions and where each is enforced
├── data_dictionary.md    full Silver/Gold schema reference + enumerated values
├── extraction_evaluation.md  AI-extraction evaluation methodology and (pending) results
├── rag_evaluation.md         RAG evaluation: retrieval and generation, round v1
└── prompt_issues.md      running log of known AI-extraction edge cases
genie/
└── instructions.md       business rules translated into Genie space instructions
sql/extract/
└── CHANGELOG.md          extraction prompt version history
datasets/
├── manifest/ manifest.csv: one row per document (source, URL, language)
├── seeds/    company lists and aliases
├── eval/rag/ RAG question set, evaluation scripts and results
└── review/   manual-review exports
```

## Documentation

- [`docs/business_rules.md`](docs/business_rules.md) — the authoritative definition of every business concept and metric used across Silver, Gold, the metric views, and Genie, with a status (`Implemented`/`Planned`/`Proposed`/`To verify`) and an enforcement layer for each rule.
- [`docs/data_dictionary.md`](docs/data_dictionary.md) — full table/column reference for Silver and Gold, plus a consolidated enumerated-values table, readable without Databricks access.
- [`docs/rag_evaluation.md`](docs/rag_evaluation.md) — how the RAG app was evaluated (34 questions, retrieval and generation scored separately) and which settings and prompt changes the results led to.
- [`docs/extraction_evaluation.md`](docs/extraction_evaluation.md) — how AI-extraction accuracy is measured against the pilot ground truth, and what's pending before real numbers land here.
- [`docs/prompt_issues.md`](docs/prompt_issues.md) — known extraction edge cases (e.g. ambiguous company-name matches, inconsistent role labels) and their status.
- [`genie/instructions.md`](genie/instructions.md) — the business rules restated as the prose a Genie space needs to answer questions correctly.

## Roadmap / known limitations

This is the first complete version of the pipeline. Shipped as-is rather than delayed for the items below, which are the known next steps:

- **Event de-duplication is a placeholder.** [`dbt/models/silver/event_dedup_map.sql`](dbt/models/silver/event_dedup_map.sql) currently maps each extracted event 1:1 to itself (`fct_events.source_count` is always `1`); real cross-document dedup (same event reported by multiple sources) is planned (`BR-EVT-06`).
- **Extraction accuracy is not scored yet.** `docs/extraction_evaluation.md` defines the methodology and ground truth; scoring the extraction output is pending. The RAG app is evaluated ([`docs/rag_evaluation.md`](docs/rag_evaluation.md)); its human-graded metrics are pending review. The Genie evaluation is next.
- **Translation errors in some Chinese sources** (for example, 亿 read as "billion", and some company names) affect a few answers. They will be fixed in the Silver translation step and then re-evaluated.
- **No currency conversion.** Monetary measures are native-currency only; always grouped/sliced by `currency` (`BR-AMT`).
- **Job runs are triggered manually.** There is no schedule yet, and new manifest rows, seeds and documents are uploaded to the landing Volume by hand.
- **No incremental/streaming ingestion in Bronze.** Bronze is a full overwrite on every run (the AI steps in Silver are incremental).
- **The RAG app runs locally** (FastAPI + Streamlit); it is not deployed as a hosted service.


**Status:** v0.2.0 is the latest tagged release (2026-11-08). Since then, `main` has added the dbt migration, CI/CD with Databricks Asset Bundles, and the RAG app with its evaluation — see [`CHANGELOG.md`](CHANGELOG.md) (`[Unreleased]`).
