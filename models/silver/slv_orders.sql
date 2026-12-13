MODEL (
  name olist_silver.slv_orders,
  kind INCREMENTAL_BY_TIME_RANGE (
    time_column order_purchase_timestamp,
    batch_size 60
  ),
  cron '@daily',
  grain order_id,
  audits (
    not_null(columns = [order_id, customer_id, order_status, order_purchase_timestamp]),
    unique_values(columns = [order_id]),
    accepted_values(
      "column" = order_status,
      is_in = [
        'created',
        'approved',
        'invoiced',
        'processing',
        'shipped',
        'delivered',
        'unavailable',
        'canceled'
      ]
    )
  )
);

SELECT
  TRIM(order_id::TEXT) AS order_id,
  TRIM(customer_id::TEXT) AS customer_id,
  LOWER(TRIM(order_status::TEXT)) AS order_status,
  order_purchase_timestamp::TIMESTAMP AS order_purchase_timestamp,
  TRY_CAST(order_approved_at AS TIMESTAMP) AS order_approved_at,
  TRY_CAST(order_delivered_carrier_date AS TIMESTAMP) AS order_delivered_carrier_date,
  TRY_CAST(order_delivered_customer_date AS TIMESTAMP) AS order_delivered_customer_date,
  TRY_CAST(order_estimated_delivery_date AS TIMESTAMP) AS order_estimated_delivery_date,
  _ingested_at
FROM olist_bronze.brz_orders
WHERE
  NOT order_id IS NULL
  AND order_purchase_timestamp::TIMESTAMP BETWEEN @start_ts AND @end_ts
QUALIFY
  ROW_NUMBER() OVER (PARTITION BY TRIM(order_id::TEXT) ORDER BY _ingested_at DESC) = 1