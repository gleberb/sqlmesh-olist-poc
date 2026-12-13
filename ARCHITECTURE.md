# Architecture

This document explains how the Olist POC is built, what happens when you run `sqlmesh plan dev` and `sqlmesh plan prod`, how the environments look afterwards, and **when the AWS Glue and Lake Formation artifacts are created**.

> The AWS services (S3, Glue, Lake Formation) are emulated by [floci](https://hub.docker.com/r/floci/floci) in this repository. The code talks to them through `AWS_ENDPOINT_URL`, so pointing it at real AWS would use the same calls.

## Contents

1. [Big picture](#1-big-picture)
2. [Models and lineage](#2-models-and-lineage)
3. [How SQLMesh environments work](#3-how-sqlmesh-environments-work)
4. [`sqlmesh plan dev`](#4-sqlmesh-plan-dev)
5. [`sqlmesh plan prod`](#5-sqlmesh-plan-prod)
6. [Publishing to the lake: when Glue and Lake Formation artifacts are created](#6-publishing-to-the-lake-when-glue-and-lake-formation-artifacts-are-created)
   - [Two copies of gold: DuckDB and the lake](#two-copies-of-gold-duckdb-and-the-lake)
7. [Deployment topologies](#7-deployment-topologies)
8. [Quality checks and the PR environment flow](#8-quality-checks-and-the-pr-environment-flow)
9. [Design decisions and known limitations](#9-design-decisions-and-known-limitations)

---

## 1. Big picture

There are **two separate concerns**, deliberately decoupled:

- **Transformation** (SQLMesh): builds bronze, silver and gold tables in DuckDB and tracks versions/environments in a *state* database.
- **Publishing** (`scripts/publish_gold.py`): copies the finished gold tables into the lake as Delta tables and registers them in Glue. It runs *after* a plan/run succeeded, never inside a model.

```mermaid
flowchart LR
    subgraph SRC["Source"]
        CSV["data/olist/*.csv"]
    end

    subgraph SM["SQLMesh (CLI, UI, CronJob)"]
        MODELS["Models, audits,<br/>macros, signals"]
    end

    subgraph STORE["State and data"]
        STATE[("State<br/>Postgres schema 'sqlmesh'<br/>or inside DuckDB for 'local'")]
        DUCK[("DuckDB warehouse<br/>physical tables + views")]
    end

    PUB["scripts/publish_gold.py"]

    subgraph LAKE["Lakehouse (floci: S3, Glue, Lake Formation)"]
        S3[("S3 bucket<br/>olist-lakehouse<br/>Delta tables")]
        GLUE["Glue Data Catalog"]
        LF["Lake Formation<br/>column-level grants"]
    end

    SETUP["scripts/setup_floci_lakehouse.py<br/>(run once)"]
    QUERY["scripts/query_via_glue.py<br/>(DuckDB delta_scan)"]

    CSV --> MODELS
    MODELS <--> STATE
    MODELS --> DUCK
    DUCK -- "reads gold views" --> PUB
    PUB --> S3
    PUB --> GLUE
    SETUP --> S3
    SETUP --> GLUE
    SETUP --> LF
    S3 --> QUERY
    GLUE --> QUERY
    LF --> QUERY
```

| Component | Role |
|---|---|
| `models/` | SQL models in three layers plus one seed |
| `audits/`, `tests/` | Data-quality checks (run during a plan) and unit tests (`sqlmesh test`) |
| `macros/`, `signals/` | `@surrogate_key`, `@br_macro_region`; a signal that checks the source CSVs exist |
| `config.yaml` | Two gateways: `platform_pg` (default) and `local` |
| `lakehouse/` | Settings (env vars only, no secrets in code) and the Delta + Glue writer |
| `scripts/` | Lake setup, publishing, audit and query scripts |
| `k8s/`, `docker-compose.yml` | Runtime stacks |

### Gateways

| Gateway | Data (DuckDB file) | State | Use |
|---|---|---|---|
| `platform_pg` (default) | `./warehouse/olist_local.duckdb` | Postgres (`SQLMESH_STATE_*` env vars) | Full stack: Compose and Kubernetes |
| `local` | `./olist_local.duckdb` | Inside the same DuckDB file | Quick local runs and CI (`--gateway local`) |

---

## 2. Models and lineage

```mermaid
flowchart LR
    subgraph BRZ["Bronze (FULL, reads CSV)"]
        b1["brz_customers"]
        b2["brz_orders<br/>signal: olist_source_files_ready"]
        b3["brz_order_items"]
        b4["brz_products"]
        b5["brz_sellers"]
    end

    SEED["seed_category_translation<br/>(SEED, seeds/*.csv)"]

    subgraph SLV["Silver (clean, dedup, typed)"]
        s1["slv_customers<br/>FULL"]
        s2["slv_orders<br/>INCREMENTAL_BY_TIME_RANGE"]
        s3["slv_order_items<br/>INCREMENTAL_BY_UNIQUE_KEY"]
        s4["slv_products<br/>FULL"]
        s5["slv_sellers_scd2<br/>SCD_TYPE_2_BY_COLUMN"]
    end

    subgraph GLD["Gold (FULL, SQL + macros)"]
        d1["dim_customers"]
        d2["dim_products"]
        d3["dim_sellers"]
        f1["fact_sales"]
    end

    b1 --> s1 --> d1
    b2 --> s2
    b3 --> s3
    b4 --> s4 --> d2
    SEED --> s4
    b5 --> s5 --> d3

    s2 --> f1
    s3 --> f1
    d1 --> f1
    d2 --> f1
    d3 --> f1
```

| Layer | Kind | What it does |
|---|---|---|
| Bronze | `FULL` | `read_csv_auto` over the raw CSV, adds `_ingested_at = @execution_ts` |
| Silver | mixed | Trims and casts, dedups by key (latest `_ingested_at` wins). Sellers are an SCD Type 2 on zip code, city and state. Products are enriched with the English category from the seed |
| Gold | `FULL` | Dimensions with surrogate keys (`@surrogate_key`) and region (`@br_macro_region`). `fact_sales` joins items, orders and the three dimensions, picking the seller version valid at purchase time |

Audits run right after each model is evaluated. Blocking audits (for example `not_null`, `unique_values`, `assert_positive_item_amounts`) abort the plan; `warn_*` audits only log a warning.

---

## 3. How SQLMesh environments work

SQLMesh separates **physical tables** from **virtual views**:

- Every model version (a *snapshot*, identified by a fingerprint of its definition) is materialized once as a physical table in a `sqlmesh__<schema>` schema, for example `sqlmesh__olist_gold.olist_gold__fact_sales__<version>`.
- An **environment** is just a set of views that point at snapshots. Creating or promoting an environment copies no data, it only repoints views.
- `prod` uses the plain schema names (`olist_gold`), every other environment gets a suffix (`olist_gold__dev`).
- The **state** database stores the snapshots, the environments (`prod`, `dev`, ...) and which time intervals of each snapshot were already computed.

```mermaid
flowchart TB
    subgraph STATE["State (Postgres or DuckDB)"]
        ENVS["_environments: prod, dev"]
        SNAPS["_snapshots: model versions"]
        INTV["_intervals: what was backfilled"]
    end

    subgraph VIRTUAL["Virtual layer (views, no data)"]
        direction LR
        PV["olist_gold.fact_sales<br/>(prod)"]
        DV["olist_gold__dev.fact_sales<br/>(dev)"]
    end

    subgraph PHYSICAL["Physical layer (tables with data)"]
        direction LR
        T1["sqlmesh__olist_gold.olist_gold__fact_sales__v1<br/>(current version)"]
        T2["sqlmesh__olist_gold.olist_gold__fact_sales__v2<br/>(new version, built by the dev plan)"]
    end

    PV --> T1
    DV --> T2
    ENVS -. "points each environment to snapshots" .-> SNAPS
    SNAPS -. "owns" .-> T1
    SNAPS -. "owns" .-> T2
```

Consequences:

- A model that did not change keeps the same snapshot, so `dev` and `prod` **share its physical table**. Only changed models (and their downstream models) get a new table.
- Changing a model never touches `prod` until you run `sqlmesh plan prod`.
- `prod` is listed under `pinned_environments`, so it is never expired. Other environments expire after a TTL and are cleaned up by the janitor.

---

## 4. `sqlmesh plan dev`

Example: `sqlmesh plan dev --start 2016-09-01 --end 2018-12-31 --auto-apply` after editing `dim_customers.sql`.

```mermaid
sequenceDiagram
    autonumber
    actor Dev as Developer
    participant CLI as sqlmesh plan dev
    participant ST as State (Postgres)
    participant DB as DuckDB warehouse

    Dev->>CLI: sqlmesh plan dev --start --end
    CLI->>CLI: Load models, macros, audits, signals from the project
    CLI->>ST: Read environments and snapshots
    CLI->>CLI: Fingerprint models and diff against prod
    Note over CLI: dim_customers changed, so dim_customers and fact_sales get new snapshots. Other models reuse prod snapshots
    CLI->>Dev: Show diff and categorize change (breaking or non-breaking)
    Dev->>CLI: Apply (or --auto-apply)
    CLI->>ST: Register new snapshots and the dev environment
    CLI->>DB: Create physical tables for the new snapshots in sqlmesh__olist_gold
    loop For each model to backfill, in DAG order
        CLI->>DB: Evaluate the model query for the missing intervals
        CLI->>DB: Run its audits (a blocking failure aborts the plan)
        CLI->>ST: Record the computed intervals
    end
    CLI->>DB: Create or replace views olist_*__dev pointing at the snapshots
    CLI->>ST: Mark the dev environment as finalized
    Note over DB: prod views are untouched. Nothing is published to S3 or Glue
```

What you get afterwards:

```mermaid
flowchart LR
    subgraph PROD["prod environment (views olist_*)"]
        P1["olist_gold.dim_customers"]
        P2["olist_gold.fact_sales"]
        P3["olist_silver.slv_customers"]
    end

    subgraph DEV["dev environment (views olist_*__dev)"]
        D1["olist_gold__dev.dim_customers"]
        D2["olist_gold__dev.fact_sales"]
        D3["olist_silver__dev.slv_customers"]
    end

    subgraph TBL["Physical tables in sqlmesh__* schemas"]
        A["dim_customers vOLD"]
        B["dim_customers vNEW"]
        C["fact_sales vOLD"]
        E["fact_sales vNEW"]
        F["slv_customers (shared)"]
    end

    P1 --> A
    P2 --> C
    P3 --> F
    D1 --> B
    D2 --> E
    D3 --> F
```

Notes:

- **Default backfill window.** Without `--start/--end`, non-prod plans only backfill the most recent day of incremental models, so `slv_orders` ends up almost empty and `fact_sales` too. That is why the README passes `--start 2016-09-01 --end 2018-12-31` for `dev`. `FULL` models are always fully refreshed.
- **`--create-from prod`** (used by CI) creates the environment from prod's current state, so only the changed models are rebuilt.
- **No lake side effects.** `plan dev` never writes to S3, Glue or Lake Formation. Publishing a dev environment is an explicit, separate step (`publish_gold.py --env dev`).

---

## 5. `sqlmesh plan prod`

Two flavours: the first plan (builds everything) and later plans after a merge.

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator or CI/CD
    participant CLI as sqlmesh plan prod
    participant ST as State (Postgres)
    participant DB as DuckDB warehouse

    Op->>CLI: sqlmesh plan prod --auto-apply (no --start/--end)
    CLI->>ST: Read prod environment, snapshots and intervals
    CLI->>CLI: Diff the project against what prod points to
    alt Snapshot already built in dev
        Note over CLI,DB: Reused. Only intervals still missing are backfilled
    else New or changed model
        CLI->>DB: Create physical table for the new snapshot
        loop DAG order, from the model start (2016-09-01) to now
            CLI->>DB: Evaluate model (batches for incremental kinds)
            CLI->>DB: Run audits (blocking failure aborts the plan)
            CLI->>ST: Record computed intervals
        end
    end
    CLI->>DB: Create or replace prod views olist_bronze, olist_silver, olist_gold, olist_seeds
    CLI->>ST: Update the prod environment to the new snapshots
    Note over DB: Promotion is a view swap. No data is copied
    Op->>Op: python scripts/publish_gold.py --env prod (separate step)
```

Rules worth remembering:

- **No `--start/--end` on prod.** SQLMesh rejects dates on a production plan without restatements. Without them, prod backfills from the `start` in `model_defaults` (2016-09-01).
- **Promotion is cheap.** If you validated a change in `dev`, applying the same change to `prod` reuses the tables already built and just repoints the views (plus any intervals not yet computed).
- **Daily runs use `sqlmesh run prod`**, not `plan`. It evaluates only models whose cron (`@daily`) interval is due, runs their audits, and does not change the model definitions.

State of the environments after the first successful prod plan, plus a dev branch:

```mermaid
flowchart TB
    subgraph WH["DuckDB catalog olist_local"]
        subgraph VIEWS["Schemas with views (virtual layer)"]
            direction LR
            V1["olist_bronze, olist_silver,<br/>olist_gold, olist_seeds<br/>= prod"]
            V2["olist_bronze__dev, olist_silver__dev,<br/>olist_gold__dev, olist_seeds__dev<br/>= dev"]
        end
        subgraph PHYS["Schemas with tables (physical layer)"]
            direction LR
            P1["sqlmesh__olist_bronze"]
            P2["sqlmesh__olist_silver"]
            P3["sqlmesh__olist_gold"]
            P4["sqlmesh__olist_seeds"]
        end
    end

    V1 --> PHYS
    V2 --> PHYS
```

---

## 6. Publishing to the lake: when Glue and Lake Formation artifacts are created

**Nothing in `sqlmesh plan` or `sqlmesh run` creates AWS artifacts.** They come from two scripts that are run explicitly:

| Step | Script | When | Creates |
|---|---|---|---|
| 1 | `scripts/setup_floci_lakehouse.py` | **Once**, before the first publish (and again if floci restarts, since it keeps state in memory) | S3 bucket `olist-lakehouse`; Glue databases `olist_bronze`, `olist_silver`, `olist_gold`, `olist_seeds`; Lake Formation settings and the column-level grants on `olist_gold.dim_customers` |
| 2 | `scripts/publish_gold.py --env <env>` | After every successful `plan prod` or `run prod` (the CronJob chains them) | Delta table files under `s3://olist-lakehouse/<database>/<table>`; the **Glue table** for each gold table (created on first publish, updated afterwards); for non-prod envs, the Glue database `olist_gold__<env>` |

```mermaid
sequenceDiagram
    autonumber
    actor Op as Operator or CronJob
    participant SET as setup_floci_lakehouse.py
    participant SM as sqlmesh plan/run prod
    participant PUB as publish_gold.py
    participant WH as DuckDB (gold views)
    participant S3 as S3 (olist-lakehouse)
    participant GL as Glue Data Catalog
    participant LF as Lake Formation

    Note over Op,LF: Once per lake (bootstrap)
    Op->>SET: python scripts/setup_floci_lakehouse.py
    SET->>S3: create_bucket olist-lakehouse
    SET->>GL: create_database olist_bronze, olist_silver, olist_gold, olist_seeds
    SET->>LF: put_data_lake_settings (admin role)
    SET->>LF: grant SELECT on olist_gold.dim_customers to AnalyticsEngineerRole (all columns)
    SET->>LF: grant SELECT on olist_gold.dim_customers to DataAnalystRole (excluding customer_zip_code_prefix)
    end

    rect rgb(240, 255, 240)
    Note over Op,LF: Every deployment or daily run
    Op->>SM: sqlmesh plan prod (or run prod)
    SM->>WH: Build and audit bronze, silver, gold
    Note over SM,WH: No AWS calls here
    Op->>PUB: python scripts/publish_gold.py --env prod
    PUB->>WH: SELECT all rows from the 4 olist_gold views
    loop For each of the 4 gold tables
        PUB->>S3: write Delta (overwrite) under s3://olist-lakehouse/olist_gold/
        PUB->>GL: get_table, then update_table or create_table (type DELTA, columns from the data)
    end
    end
```

Details:

- **Delta write.** Each publish is a full overwrite (`mode="overwrite"`, `schema_mode="overwrite"`), producing a new Delta version.
- **Glue table.** The columns are derived from the Arrow schema of the DataFrame, with `table_type=DELTA` and the S3 location. The first publish creates it, later publishes update it, so schema changes propagate.
- **Environment isolation.** `--env prod` publishes to the `olist_gold` database and `s3://olist-lakehouse/olist_gold/`. Any other env publishes to `olist_gold__<env>` and `s3://olist-lakehouse/olist_gold__<env>/`, and the script creates that Glue database on demand. Prod data is never overwritten by a dev/PR environment.
- **Empty tables are skipped.** If a gold view has 0 rows, the script keeps the previous lake version and exits with code 1.
- **Lake Formation grants** exist only for `olist_gold.dim_customers` in the `olist_gold` database. Tables in `olist_gold__<env>` databases and the other gold tables have no grants.
- **Read side.** `scripts/query_via_glue.py` lists the Glue tables, reads the Lake Formation grants to compute which columns each role may see, and queries the Delta files with DuckDB `delta_scan`. The column filtering is computed by the script for demonstration. DuckDB itself does not enforce the grants.
- **Unused databases.** `olist_bronze`, `olist_silver` and `olist_seeds` are created in Glue for a consistent catalog layout, but nothing publishes bronze, silver or seed tables to the lake yet.

Bootstrap order matters: `setup_floci_lakehouse.py` must run **before** the first `publish_gold.py`, otherwise the bucket does not exist (`NoSuchBucket`).

### Two copies of gold: DuckDB and the lake

The gold models do not mention Delta or S3. They are plain SQL (`kind FULL`) that SQLMesh materializes as regular tables in DuckDB. The Delta format only appears in the publishing step. As a result, **every gold table exists twice**:

```mermaid
flowchart LR
    subgraph DUCK["DuckDB (working copy, owned by SQLMesh)"]
        VW["View olist_gold.fact_sales"] --> PT["Physical table<br/>sqlmesh__olist_gold.olist_gold__fact_sales__version"]
    end

    PUBS["publish_gold.py<br/>(explicit step, full overwrite)"]

    subgraph LK["Lake (serving copy)"]
        DL[("Delta files<br/>s3://olist-lakehouse/olist_gold/fact_sales")]
        GT["Glue table olist_gold.fact_sales<br/>metadata only: columns + S3 location"]
        GT -. "points to" .-> DL
    end

    VW -- "SELECT all rows" --> PUBS
    PUBS --> DL
    PUBS --> GT
```

| | DuckDB copy | Lake copy |
|---|---|---|
| What it is | Physical table plus the `olist_gold` view | Delta files in S3 plus a Glue table that only stores metadata |
| Built by | `sqlmesh plan` / `sqlmesh run` | `scripts/publish_gold.py` |
| Audited | Yes, audits run when the model is evaluated | Indirectly: only data that already passed the audits gets published |
| Used by | SQLMesh itself, ad hoc queries (`sqlmesh fetchdf`) | Consumers that read through Glue, such as Athena or DuckDB `delta_scan` |
| Updated | On every plan or run | **Only when `publish_gold.py` runs** |

Where each piece is defined in the code:

- **Which tables are published:** `GOLD_TABLES` in `scripts/publish_gold.py`. A new gold model reaches the lake only if it is added to that list.
- **How it is written as Delta:** `write_deltalake(..., mode="overwrite", schema_mode="overwrite")` in `lakehouse/delta_glue.py`, to `s3://olist-lakehouse/<database>/<table>`.
- **How Glue knows it is Delta:** the `table_type: DELTA` and `classification: delta` parameters on the Glue table, also in `lakehouse/delta_glue.py`.

Implications:

- **The lake copy can be stale.** A plan or run that is not followed by a publish leaves DuckDB newer than the Delta tables. The CronJob chains both commands, but when you run them by hand, the publish is your responsibility.
- **Duplicated storage and reloads.** The volume is small here, but every publish rewrites the whole table.
- **Two possible sources of truth.** A query against DuckDB and a query against the lake can differ between one publish and the next.

Why it is built this way: the Delta write used to live inside the Python models. That meant a `plan dev` overwrote the prod lake and data that failed a blocking audit was still published, so the write was moved out of the models (see the design decisions in section 9).

Ways to reduce the duplication, if it becomes a problem:

1. **Keep it and make the publish part of every deployment** (CI/CD chains `plan prod` or `run prod` with `publish_gold.py`). Smallest change, and the right choice for this POC.
2. **Make the lake the only home of gold**, using an engine that writes Delta tables directly (for example Spark or Trino). It removes the duplication but is a large change of stack.
3. **Publish only what is consumed externally** by shrinking `GOLD_TABLES` (for example only `fact_sales` and `dim_customers`).

---

## 7. Deployment topologies

```mermaid
flowchart TB
    subgraph LOCAL["Local path (gateway local)"]
        L1["sqlmesh on your machine"] --> L2[("olist_local.duckdb<br/>data + state")]
    end

    subgraph COMPOSE["Docker Compose path (gateway platform_pg)"]
        C1["sqlmesh and scripts<br/>on your machine"]
        C2[("Postgres container<br/>state")]
        C3["floci container<br/>S3, Glue, Lake Formation"]
        C4[("warehouse/olist_local.duckdb<br/>data")]
        C1 --> C2
        C1 --> C3
        C1 --> C4
    end

    subgraph K8S["Kubernetes path (namespace sqlmesh-platform)"]
        direction TB
        K1["sqlmesh-web Deployment<br/>sqlmesh ui :8000"]
        K2["CronJob sqlmesh-daily-run<br/>0 6 * * *<br/>sqlmesh run prod, then publish_gold.py"]
        K3[("PVC duckdb-warehouse<br/>/app/warehouse")]
        K4["postgres Deployment<br/>+ PVC (state)"]
        K5["floci Deployment<br/>(in-memory lake)"]
        KS["Secret sqlmesh-secrets<br/>(from .env)"]
        K1 --> K3
        K2 --> K3
        K1 --> K4
        K2 --> K4
        K2 --> K5
        K1 --> K5
        KS -. "envFrom" .-> K1
        KS -. "envFrom" .-> K2
        KS -. "envFrom" .-> K4
    end
```

- Credentials are never in code: `config.yaml` reads `SQLMESH_STATE_*` through `env_var()`, and `lakehouse/settings.py` requires `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` from the environment. Compose reads `.env`; Kubernetes reads the Secret.
- The web UI and the CronJob share one `ReadWriteOnce` PVC. DuckDB allows a single writer, so avoid running a plan from the UI while the CronJob runs.
- The floci pod keeps everything in memory. If it restarts, rerun `setup_floci_lakehouse.py` and `publish_gold.py`.

---

## 8. Quality checks and the PR environment flow

The repository has no hosted CI pipeline. Checks are run locally (or by a pipeline you add):

```mermaid
flowchart LR
    subgraph LOCALCHK["Local checks (gateway local, no secrets)"]
        C1["sqlmesh format --check"] --> C2["sqlmesh lint"] --> C3["sqlmesh test"]
    end

    subgraph EPH["Ephemeral PR environment (scripts/ci_pr_check.sh, needs the Compose stack)"]
        E1["sqlmesh test"] --> E2["plan PR_ENV --create-from prod"] --> E3["table_diff prod:PR_ENV<br/>on fact_sales"]
    end

    LOCALCHK -. "before committing" .-> EPH
```

`scripts/ci_pr_check.sh` is the end-to-end PR flow: it creates a virtual environment from prod, so only the changed models are rebuilt, and diffs `fact_sales` against prod. It does not publish anything to the lake. Wire it into a pipeline of your choice if you want it automated.

---

## 9. Design decisions and known limitations

| Decision | Why |
|---|---|
| Publishing is separate from the models | A plan on `dev` or a PR must not write to the lake, and data that fails a blocking audit must never be published |
| Gold models are SQL using macros | One definition of surrogate keys and regions, set-based execution instead of row-by-row pandas |
| Environment-specific Glue databases and S3 prefixes | A non-prod environment can be published without overwriting prod |
| Secrets only via environment variables | No credentials in code, config or images (`.env` is in `.gitignore` and `.dockerignore`) |

Known limitations:

- Bronze is `FULL` and re-reads the CSVs on every run, so `_ingested_at` means "load time", and silver deduplication by `_ingested_at` is only a tie-breaker until bronze becomes incremental.
- `fact_sales` falls back to a hashed key when a dimension row is missing. The `warn_fact_sales_orphan_keys` audit reports those rows.
- Lake Formation grants are defined only for `dim_customers`, and only the gold layer is published.
- Each publish overwrites the full Delta table; there is no incremental publish.
- Gold exists in two places (DuckDB and the lake) and the lake copy is only as fresh as the last publish; see [Two copies of gold](#two-copies-of-gold-duckdb-and-the-lake).
