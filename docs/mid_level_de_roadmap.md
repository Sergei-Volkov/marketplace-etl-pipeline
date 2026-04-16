# Mid-Level DE Upgrade Roadmap

## Goal
Move this marketplace pipeline from a strong portfolio project to a more production-style data engineering case that supports a stronger mid-level CV narrative.

## Current baseline
Already in place:
- Python ETL flow for extract, transform, and load
- Airflow DAG and local CLI execution path
- Docker-based local orchestration
- SQL warehouse output and CSV exports
- Optional OpenAI-based semantic ranking
- Automated regression tests for core pipeline behavior

## Highest-impact roadmap

### Phase 1 — CI and quality gate
Priority: very high
Estimated effort: 1–2 days

Tasks:
- Add a GitHub Actions workflow for tests on push and pull request
- Add linting and formatting checks
- Add a simple status badge in the README

Success criteria:
- Every change is automatically validated
- Broken commits are caught before merge

Why it matters:
- Fastest credibility gain for the repository
- Strong signal of engineering discipline

---

### Phase 2 — Incremental and idempotent loading
Priority: very high
Estimated effort: 2–4 days

Tasks:
- Replace overwrite-style loading with upsert or merge logic
- Introduce stable item keys and deduplication rules
- Keep run history separate from final item state
- Make reruns safe without duplicating records

Success criteria:
- Running the same job twice does not duplicate the warehouse contents
- New runs only insert or update changed rows

Why it matters:
- This is one of the strongest data engineering signals on a CV

---

### Phase 3 — Data quality validation
Priority: high
Estimated effort: 1–2 days

Tasks:
- Add checks for required columns, null values, and numeric ranges
- Warn or fail on bad input before loading to the warehouse
- Store quality check results in run metadata
- Add regression tests for failed validation paths

Success criteria:
- Bad data is caught explicitly and reported clearly
- Pipeline runs have visible quality status

Why it matters:
- Shows reliability thinking, not just feature building

---

### Phase 4 — Better warehouse modeling
Priority: high
Estimated effort: 2–3 days

Tasks:
- Separate staging tables from curated outputs
- Add a cleaner schema for current items, run history, and top-ranked views
- Document table purposes and expected grain

Success criteria:
- Warehouse layout is easier to query and explain
- Project demonstrates modeling judgment, not only scripting

Why it matters:
- Stronger DE architecture signal for interviews and CV review

---

### Phase 5 — Observability and run metrics
Priority: medium
Estimated effort: 1–2 days

Tasks:
- Expand structured logging
- Record row counts, warnings, failures, and timing per run
- Add a lightweight dashboard or run summary report
- Improve Telegram notifications to report status, not only results

Success criteria:
- Pipeline health is visible without reading raw logs line by line

Why it matters:
- Makes the system feel operable rather than only executable

---

### Phase 6 — Cloud-ready deployment
Priority: medium
Estimated effort: 3–5 days

Tasks:
- Add object storage support for raw and processed artifacts
- Externalize environment configuration cleanly for dev and prod
- Document a minimal cloud deployment path
- Optionally deploy scheduled runs in a hosted environment

Success criteria:
- Repo can be described as cloud-ready, not only local-machine ready

Why it matters:
- Adds practical platform depth that recruiters notice quickly

## Recommended implementation order
1. CI and linting
2. Idempotent loads
3. Data quality checks
4. Warehouse modeling
5. Observability
6. Cloud deployment

## Best three improvements for CV impact
If time is limited, do these first:
1. CI and quality gates
2. Incremental and idempotent loading
3. Data quality validation

## Example stronger CV framing after these upgrades
Built a production-style data pipeline with Airflow orchestration, idempotent ETL, data quality validation, warehouse modeling, automated CI checks, and cloud-ready deployment.

## Suggested next implementation target inside this repo
Start with:
- GitHub Actions CI workflow
- deduplicated warehouse loading in the loader module
- validation checks before warehouse writes
