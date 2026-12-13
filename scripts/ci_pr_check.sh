#!/usr/bin/env bash
set -euo pipefail

PR_ENV="${1:?Usage: ./scripts/ci_pr_check.sh <pr_env_name>}"
echo "=== [CI Step 1/4] Running SQLMesh Unit Tests ==="
docker compose run --rm sqlmesh-runner test
echo "=== [CI Step 2/4] Creating Ephemeral PR Environment: ${PR_ENV} ==="
docker compose run --rm sqlmesh-runner plan "${PR_ENV}" \
  --create-from prod \
  --auto-apply \
  --no-prompts
echo "=== [CI Step 3/4] Running Data Diff (prod vs ${PR_ENV}) ==="
docker compose run --rm sqlmesh-runner table_diff "prod:${PR_ENV}" olist_gold.fact_sales
echo "=== [CI Step 4/4] PR Validation Complete for ${PR_ENV} ==="
