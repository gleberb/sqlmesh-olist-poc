MODEL (
  name olist_bronze.brz_order_items,
  kind FULL,
  cron '@daily',
  grain (order_id, order_item_id),
  audits (
    not_null(columns = [order_id, order_item_id]),
    unique_combination_of_columns(columns = [order_id, order_item_id])
  )
);

SELECT
  *,
  @execution_ts::TIMESTAMP AS _ingested_at
FROM read_csv_auto('data/olist/olist_order_items_dataset.csv', header = TRUE)