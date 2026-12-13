MODEL (
  name olist_bronze.brz_sellers,
  kind FULL,
  cron '@daily',
  grain seller_id,
  audits (not_null(columns = [seller_id]), unique_values(columns = [seller_id]))
);

SELECT
  *,
  @execution_ts::TIMESTAMP AS _ingested_at
FROM read_csv_auto('data/olist/olist_sellers_dataset.csv', header = TRUE)