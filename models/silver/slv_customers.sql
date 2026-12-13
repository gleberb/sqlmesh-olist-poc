MODEL (
  name olist_silver.slv_customers,
  kind FULL,
  cron '@daily',
  grain customer_id,
  audits (
    not_null(columns = [customer_id, customer_unique_id, customer_state]),
    unique_values(columns = [customer_id])
  )
);

SELECT
  TRIM(customer_id::TEXT) AS customer_id,
  TRIM(customer_unique_id::TEXT) AS customer_unique_id,
  LPAD(TRIM(customer_zip_code_prefix::TEXT), 5, '0') AS customer_zip_code_prefix,
  UPPER(TRIM(customer_city::TEXT)) AS customer_city,
  UPPER(TRIM(customer_state::TEXT)) AS customer_state,
  _ingested_at
FROM olist_bronze.brz_customers
WHERE
  NOT customer_id IS NULL
QUALIFY
  ROW_NUMBER() OVER (PARTITION BY TRIM(customer_id::TEXT) ORDER BY _ingested_at DESC) = 1