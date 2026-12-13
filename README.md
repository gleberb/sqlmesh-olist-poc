# SQLMesh Olist POC

Medallion pipeline (bronze → silver → gold) over the public Olist e-commerce dataset, built with [SQLMesh](https://sqlmesh.com), DuckDB, Postgres as the state backend, and optional publishing of the gold layer to Delta Lake + Glue (emulated by floci).

```
data/olist/*.csv ─► bronze (FULL) ─► silver (incremental / SCD2) ─► gold (dims + fact_sales)
                                                                        └─► scripts/publish_gold.py ─► Delta (S3) + Glue
```

For a deeper explanation (environments, what `plan dev` and `plan prod` do, and when the Glue and Lake Formation artifacts are created), see [ARCHITECTURE.md](ARCHITECTURE.md).

## Layout

| Folder | Contents |
|---|---|
| `models/bronze`, `silver`, `gold`, `seeds` | SQLMesh SQL models (gold uses the `@surrogate_key` and `@br_macro_region` macros) |
| `audits/` | Custom audits (blocking and `warn_*`) |
| `tests/` | Unit tests (`sqlmesh test`) |
| `macros/`, `signals/` | Python macros and the signal that checks the source CSVs are available |
| `lakehouse/`, `scripts/` | Delta/Glue publishing, floci setup, audit and query scripts |
| `k8s/`, `docker-compose.yml`, `Dockerfile` | Postgres + floci stack (Compose and Kubernetes) |

## Test locally (DuckDB only, no Docker)

This is the shortest path. It uses the `local` gateway (state stored in DuckDB itself), so it needs no Postgres, S3 or credentials.

**Prerequisites:** Python 3.12+ and git.

1. **Install the dependencies**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Download the dataset** [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (Kaggle; see [Data source and attribution](#data-source-and-attribution)) and put the CSVs in `data/olist/` (the folder is git-ignored). The models need these files:
   ```
   data/olist/olist_customers_dataset.csv
   data/olist/olist_orders_dataset.csv
   data/olist/olist_order_items_dataset.csv
   data/olist/olist_products_dataset.csv
   data/olist/olist_sellers_dataset.csv
   ```

3. **Run the unit tests** (they don't need the CSVs)
   ```bash
   sqlmesh --gateway local test
   ```
   Expected: `Successfully Ran 17 Tests`.

4. **Check formatting and lint** (recommended before every commit)
   ```bash
   sqlmesh --gateway local format --check
   sqlmesh --gateway local lint
   ```
   To fix formatting: `sqlmesh --gateway local format`.

5. **Create a development environment and load the full history**
   ```bash
   sqlmesh --gateway local plan dev --start 2016-09-01 --end 2018-12-31 --auto-apply --no-prompts
   ```
   Without `--start/--end`, `slv_orders` (incremental) only loads the last day and `fact_sales` ends up empty. The audits run as part of the plan; the `warn_untranslated_categories` warning (≈2,058 rows) is expected and does not block.

6. **Query the results** (the `dev` environment views live in `<schema>__dev`)
   ```bash
   sqlmesh --gateway local fetchdf "SELECT COUNT(*) AS row_count, SUM(total_item_amount) AS revenue FROM olist_gold__dev.fact_sales"
   sqlmesh --gateway local fetchdf "SELECT customer_region, COUNT(DISTINCT order_id) AS orders FROM olist_gold__dev.fact_sales f JOIN olist_gold__dev.dim_customers c USING (customer_sk) GROUP BY 1 ORDER BY 2 DESC"
   ```
   Expected: `fact_sales` has 112,650 rows (one per order item).

7. **(Optional) Explore the UI and lineage**
   ```bash
   sqlmesh --gateway local ui
   ```

To start over, delete `olist_local.duckdb` (and `.cache/`).

## Full stack with Docker Compose (Postgres + floci + Delta/Glue)

Uses the default `platform_pg` gateway: state in Postgres and the gold layer published to the emulated lake (floci). `sqlmesh` and the scripts run on your machine; only Postgres and floci run in containers. Requires Docker (for example `colima start`, without Kubernetes) and the Python environment from the local path (step 1).

The commands below are a single sequence; run them in order, in the same terminal, from the project root.

1. **Configure the variables** (floci values can be dummy; never commit `.env`)
   ```bash
   cp .env.example .env
   # edit .env: set SQLMESH_STATE_PASSWORD, AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY
   ```
   For random values (no special characters): `openssl rand -hex 24`.

2. **Start from a clean state.** The SQLMesh state (Postgres) and the data (DuckDB in `warehouse/`) must be created together; an old volume keeps the old password and the state of previous runs.
   ```bash
   source .venv/bin/activate
   set -a; source .env; set +a
   docker compose down -v                  # stops compose and deletes the Postgres volume
   rm -f warehouse/olist_local.duckdb*     # deletes old data, if any
   mkdir -p warehouse
   ```

3. **Start Postgres and floci** and wait for Postgres to become healthy
   ```bash
   docker compose up -d postgres floci
   until [ "$(docker inspect -f '{{.State.Health.Status}}' sqlmesh-state-pg)" = healthy ]; do sleep 2; done
   ```

4. **Create the bucket, the Glue databases and the Lake Formation policies** (floci keeps everything in memory: repeat this step whenever it restarts)
   ```bash
   python scripts/setup_floci_lakehouse.py
   ```

5. **Apply the plan to prod.** Don't use `--start/--end` here: SQLMesh rejects dates on a production plan without restatements, and without them the plan loads the whole history from the models' `start` (2016-09-01).
   ```bash
   sqlmesh plan prod --auto-apply --no-prompts
   ```
   The `warn_untranslated_categories` warning (≈2,058 rows) is expected and does not block.

6. **Publish the gold layer to the lake** (Delta + Glue). The write does not happen inside the models: it only runs after the plan/run, so only data that passed the audits gets published.
   ```bash
   python scripts/publish_gold.py --env prod
   ```
   Expected: `dim_customers` 99,441, `dim_products` 32,951, `dim_sellers` 3,095 and `fact_sales` 112,650 rows. Other environments publish to `olist_gold__<env>` and never touch prod.

7. **Verify**
   ```bash
   python scripts/query_via_glue.py
   SQLMESH_STATE_PORT=5432 AWS_ENDPOINT_URL=http://localhost:4566 python scripts/platform_audit.py
   ```
   The first one shows the Glue catalog, the Lake Formation policy (the analyst role can't see `customer_zip_code_prefix`) and revenue by region via `delta_scan` (Sudeste: 67,706 orders).

8. **Subsequent runs** (what the CronJob does daily)
   ```bash
   sqlmesh run prod && python scripts/publish_gold.py --env prod
   ```

9. **Stop everything** (`-v` also deletes the Postgres volume)
   ```bash
   docker compose down -v
   ```

## Full stack on Kubernetes (Colima)

An alternative to the previous section: Postgres, floci, the SQLMesh UI and the daily CronJob run as pods in the `sqlmesh-platform` namespace. It only makes sense if you want to test the manifests in `k8s/`; for development, Docker Compose is enough. Requires `colima`, `docker` and `kubectl`, a filled-in `.env` (step 1 of the previous section) and the CSVs in `data/olist/` (they are baked into the image).

Both paths use port 4566 on your machine (the Compose floci and the cluster port-forward), so **never run both at the same time**. You will use **two terminals**: A for the commands and B only for the port-forward.

**Terminal A**

1. **Stop the Docker Compose stack**, if it is running, and check
   ```bash
   docker compose down        # use `down -v` to also delete the Postgres volume
   docker ps                  # must not list `sqlmesh-state-pg` or `floci`
   ```

2. **Start Colima with Kubernetes**
   ```bash
   colima stop                # only if it was already running without Kubernetes
   colima start --kubernetes
   kubectl config use-context colima
   kubectl get nodes          # the node should show as Ready
   ```

3. **Build the image** the manifests use (`sqlmesh-olist:day10`, `imagePullPolicy: Never`). `.dockerignore` keeps `.env`, `.duckdb` files, logs and the cache out of the image.
   ```bash
   docker build -t sqlmesh-olist:day10 .
   ```

4. **Start from a clean namespace** and create the Secret from your `.env` values (they are neither written to a file nor printed to the terminal). Deleting the namespace guarantees an empty floci, a new Postgres with the Secret's password and a new DuckDB on the PVC.
   ```bash
   set -a; source .env; set +a
   kubectl delete namespace sqlmesh-platform --ignore-not-found --wait=true
   kubectl apply -f k8s/00-namespace.yaml
   kubectl -n sqlmesh-platform create secret generic sqlmesh-secrets \
     --from-literal=POSTGRES_USER="$SQLMESH_STATE_USER" \
     --from-literal=POSTGRES_PASSWORD="$SQLMESH_STATE_PASSWORD" \
     --from-literal=POSTGRES_DB="$SQLMESH_STATE_DB" \
     --from-literal=SQLMESH_STATE_USER="$SQLMESH_STATE_USER" \
     --from-literal=SQLMESH_STATE_PASSWORD="$SQLMESH_STATE_PASSWORD" \
     --from-literal=SQLMESH_STATE_DB="$SQLMESH_STATE_DB" \
     --from-literal=AWS_ACCESS_KEY_ID="$AWS_ACCESS_KEY_ID" \
     --from-literal=AWS_SECRET_ACCESS_KEY="$AWS_SECRET_ACCESS_KEY"
   ```

5. **Apply the manifests** and wait for the pods to be ready
   ```bash
   kubectl apply -f k8s/01-postgres.yaml -f k8s/02-floci.yaml -f k8s/03-sqlmesh-web.yaml -f k8s/04-sqlmesh-cronjob.yaml
   kubectl -n sqlmesh-platform wait --for=condition=Available deploy --all --timeout=240s
   ```

**Terminal B** (keep it open for the rest of the procedure)

6. **Expose the cluster's floci** on your machine
   ```bash
   kubectl -n sqlmesh-platform port-forward svc/floci 4566:4566
   ```

**Terminal A**

7. **Create the bucket, the Glue databases and the policies** in the cluster's floci, and confirm the bucket exists there
   ```bash
   source .venv/bin/activate
   set -a; source .env; set +a
   python scripts/setup_floci_lakehouse.py
   python -c "import boto3; from lakehouse import settings; print([b['Name'] for b in boto3.client('s3', **settings.aws_kwargs()).list_buckets()['Buckets']])"
   ```
   It should print `['olist-lakehouse']`.

8. **Apply the plan to prod and publish the gold layer, inside the cluster** (DuckDB lives on the PVC at `/app/warehouse`; the state lives in the cluster's Postgres)
   ```bash
   kubectl -n sqlmesh-platform exec deploy/sqlmesh-web -- sqlmesh plan prod --auto-apply --no-prompts
   kubectl -n sqlmesh-platform exec deploy/sqlmesh-web -- python scripts/publish_gold.py --env prod
   ```
   Expected: the same counts as Docker Compose (`fact_sales` 112,650 rows).

9. **Verify**
   ```bash
   python scripts/query_via_glue.py        # uses the port-forward from Terminal B
   ```
   For the SQLMesh UI, stop the floci port-forward (or open a third terminal) and run `kubectl -n sqlmesh-platform port-forward svc/sqlmesh-web 8000:8000`; it is served at http://localhost:8000. To trigger the CronJob without waiting for 6 AM:
   ```bash
   kubectl -n sqlmesh-platform create job --from=cronjob/sqlmesh-daily-run run-manual
   kubectl -n sqlmesh-platform logs -f job/run-manual
   ```
   `scripts/platform_audit.py` needs Postgres reachable from outside the cluster: open `kubectl -n sqlmesh-platform port-forward svc/postgres 5432:5432` and run `SQLMESH_STATE_PORT=5432 python scripts/platform_audit.py`.

10. **Stop and clean up**
    ```bash
    # Terminal B: Ctrl+C on the port-forward
    kubectl delete namespace sqlmesh-platform      # removes pods, the Secret and the volumes (PVCs)
    colima stop                                    # stops the VM, including Kubernetes
    ```
    To delete the VM and the image for good: `colima delete`. To go back to Docker Compose later, start Colima without Kubernetes (`colima start`).

## Troubleshooting

| Error | Cause and fix |
|---|---|
| `password authentication failed for user "sqlmesh"` | Postgres only applies the password when it creates the volume. Redo the "clean state" step (`docker compose down -v`) or change the password inside the database: `printf "ALTER USER %s PASSWORD '%s';\n" "$SQLMESH_STATE_USER" "$SQLMESH_STATE_PASSWORD" \| docker exec -i sqlmesh-state-pg psql -U "$SQLMESH_STATE_USER" -d "$SQLMESH_STATE_DB"` |
| `The start and end dates can't be set for a production plan without restatements` | Remove `--start/--end` from `plan prod`. |
| `CatalogException: Table ... does not exist` | State (Postgres) and data (DuckDB) are out of sync. Reset both together (the "clean state" step). |
| `NoSuchBucket` | The floci setup didn't run against the right floci, or floci restarted (it keeps everything in memory). Make sure Compose is stopped, keep the port-forward open and run `setup_floci_lakehouse.py` again. |
| `Missing required environment variable ...` | The terminal didn't load `.env`: `set -a; source .env; set +a`. |
| Pod in `CreateContainerConfigError` | The `sqlmesh-secrets` Secret is missing or incomplete (Kubernetes step 4). See `kubectl -n sqlmesh-platform describe pod <name>`. |

## Quality checks (no hosted CI)

This repository has no CI pipeline; run the checks locally before committing:

```bash
sqlmesh --gateway local format --check
sqlmesh --gateway local lint
sqlmesh --gateway local test
```

`scripts/ci_pr_check.sh <env>` is an end-to-end flow for an ephemeral PR environment (tests, plan from prod and `table_diff`). It requires the Docker Compose stack above and is meant to be run by hand or wired into a pipeline of your choice.

## Known limitations

- Bronze is `FULL` and re-reads the whole CSVs on every run; `_ingested_at` is the load time (`@execution_ts`).
- `fact_sales` uses a hashed fallback key when the dimension row is missing; the `warn_fact_sales_orphan_keys` audit warns when that happens.

## Data source and attribution

The data comes from the **Brazilian E-Commerce Public Dataset by Olist**, published by Olist on Kaggle: <https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce>. It contains real, anonymized orders placed at Olist between 2016 and 2018.

- The dataset is licensed under **CC BY-NC-SA 4.0** ([license text](https://creativecommons.org/licenses/by-nc-sa/4.0/)): attribution is required, commercial use is not allowed, and derivative works must be shared under the same license. Check the Kaggle page for the current terms.
- The raw CSVs are **not included** in this repository (`data/` is git-ignored); download them from Kaggle as described above.
- The only dataset file in the repository is `seeds/product_category_name_translation.csv` (a small Portuguese-to-English category lookup, taken from the same dataset). It remains under the dataset's license, not Apache-2.0.
- Tables and files produced by running the pipeline (DuckDB, Delta tables) are derived from the dataset and inherit its license terms.

## License

The source code in this repository is licensed under the [Apache License 2.0](LICENSE). This license does not cover the Olist dataset or the seed file derived from it, which follow the terms described in [Data source and attribution](#data-source-and-attribution).
