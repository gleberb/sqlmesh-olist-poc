MODEL (
  name olist_bronze.brz_customers,
  kind FULL,
  cron '@daily',
  grain customer_id,
  audits (not_null(columns = [customer_id]), unique_values(columns = [customer_id]))
);

SELECT
  *,
  @execution_ts::TIMESTAMP AS _ingested_at
FROM read_csv_auto('data/olist/olist_customers_dataset.csv', header = TRUE)