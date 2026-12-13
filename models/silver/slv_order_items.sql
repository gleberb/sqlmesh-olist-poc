MODEL (
  name olist_silver.slv_order_items,
  kind INCREMENTAL_BY_UNIQUE_KEY (
    unique_key (order_id, order_item_id)
  ),
  cron '@daily',
  grain (order_id, order_item_id),
  audits (
    not_null(columns = [order_id, order_item_id, product_id, seller_id]),
    unique_combination_of_columns(columns = [order_id, order_item_id]),
    assert_positive_item_amounts
  )
);

SELECT
  TRIM(order_id::TEXT) AS order_id,
  order_item_id::INT AS order_item_id,
  TRIM(product_id::TEXT) AS product_id,
  TRIM(seller_id::TEXT) AS seller_id,
  TRY_CAST(shipping_limit_date AS TIMESTAMP) AS shipping_limit_date,
  price::DECIMAL(10, 2) AS price,
  freight_value::DECIMAL(10, 2) AS freight_value,
  (
    price::DECIMAL(10, 2) + freight_value::DECIMAL(10, 2)
  ) AS total_item_amount,
  _ingested_at
FROM olist_bronze.brz_order_items
WHERE
  NOT order_id IS NULL AND NOT order_item_id IS NULL
QUALIFY
  ROW_NUMBER() OVER (PARTITION BY TRIM(order_id::TEXT), order_item_id::INT ORDER BY _ingested_at DESC) = 1