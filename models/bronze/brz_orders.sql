MODEL (
  name olist_bronze.brz_orders,
  kind FULL,
  cron '@daily',
  grain order_id,
  audits (not_null(columns = [order_id]), unique_values(columns = [order_id])),
  signals [olist_source_files_ready()]
);

SELECT
  *,
  @execution_ts::TIMESTAMP AS _ingested_at
FROM read_csv_auto('data/olist/olist_orders_dataset.csv', header = TRUE)