MODEL (
  name olist_gold.fact_sales,
  kind FULL,
  cron '@daily',
  grain (order_id, order_item_id),
  audits (
    not_null(
      columns = [sales_sk, order_id, order_item_id, customer_sk, product_sk, seller_sk]
    ),
    unique_combination_of_columns(columns = [order_id, order_item_id]),
    assert_positive_item_amounts,
    warn_fact_sales_orphan_keys
  )
);

WITH sellers_scd AS (
  SELECT
    seller_sk,
    seller_id,
    CASE
      WHEN ROW_NUMBER() OVER (PARTITION BY seller_id ORDER BY valid_from ASC) = 1
      THEN '1900-01-01 00:00:00'::TIMESTAMP
      ELSE valid_from
    END AS effective_from, /* first version covers all history before it was first seen */
    COALESCE(valid_to, '9999-12-31 23:59:59'::TIMESTAMP) AS effective_to
  FROM olist_gold.dim_sellers
)
SELECT
  @surrogate_key(oi.order_id, oi.order_item_id) AS sales_sk,
  oi.order_id,
  oi.order_item_id,
  COALESCE(dc.customer_sk, @surrogate_key(o.customer_id)) AS customer_sk,
  COALESCE(dp.product_sk, @surrogate_key(oi.product_id)) AS product_sk,
  ds.seller_sk,
  o.order_status,
  o.order_purchase_timestamp,
  o.order_purchase_timestamp::DATE AS order_date,
  oi.price,
  oi.freight_value,
  oi.total_item_amount,
  oi.total_item_amount >= 200 AS is_high_value_item
FROM olist_silver.slv_order_items AS oi
INNER JOIN olist_silver.slv_orders AS o
  ON oi.order_id = o.order_id
LEFT JOIN olist_gold.dim_customers AS dc
  ON o.customer_id = dc.customer_id
LEFT JOIN olist_gold.dim_products AS dp
  ON oi.product_id = dp.product_id
LEFT JOIN sellers_scd AS ds
  ON oi.seller_id = ds.seller_id
  AND o.order_purchase_timestamp >= ds.effective_from
  AND o.order_purchase_timestamp < ds.effective_to