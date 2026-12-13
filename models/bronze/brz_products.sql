MODEL (
  name olist_bronze.brz_products,
  kind FULL,
  cron '@daily',
  grain product_id,
  audits (not_null(columns = [product_id]), unique_values(columns = [product_id]))
);

SELECT
  *,
  @execution_ts::TIMESTAMP AS _ingested_at
FROM read_csv_auto('data/olist/olist_products_dataset.csv', header = TRUE)