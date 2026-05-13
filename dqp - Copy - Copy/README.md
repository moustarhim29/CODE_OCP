# OCP Data Quality Platform

DuckDB-backed scan engine + Streamlit cockpit + PostgreSQL metadata store.

## Layout

```
app.py                  Streamlit entrypoint
worker.py               Standalone scheduled scan + email digests
src/
  config.py             Env-driven configuration
  core/                 Engine, alerting, Excel rule loader
  db/repository.py      PostgreSQL metadata layer
  services/             Scan, issue, correction, scan-result orchestration
  ui/                   Streamlit pages + reusable components
sql/procurement/        SQL rule library (PR-*, RFP-*, RFQ-*)
data/extracts/          Source extracts (bronze / silver / gold)
dq_rules.xlsx           Rule catalogue consumed by the engine
regles.xlsx             Business-owner rule catalogue 
```

## Quick start

```bash
cp .env.example .env       # then edit credentials
podman compose up -d       # starts postgres + streamlit-app + worker
```

The cockpit is served on http://localhost:8502.



## Configuration

Every variable consumed by the application uses the `DQ_` prefix. See
`.env.example` for the full list. The most relevant:

| Variable             | Default                    | Purpose                              |
|----------------------|----------------------------|--------------------------------------|
| `DQ_DATA_MODE`       | `dev`                      | `dev` (CSV/Excel extracts)           |
| `DQ_DATABASE_URL`    | —                          | PostgreSQL connection (preferred over PG_* parts)    |
| `DQ_EXTRACTS_DIR`    | `data/extracts`            | Root of the source extracts          |
| `DQ_RULES_PATH`      | `dq_rules.xlsx`            | Rule catalogue                       |
| `DQ_SCAN_WORKERS`    | `4`                        | Tables scanned in parallel           |
| `DQ_RULE_WORKERS`    | `4`                        | Rules executed in parallel per table |
