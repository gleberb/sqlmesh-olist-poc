MODEL (
  name olist_gold.dim_customers,
  kind FULL,
  cron '@daily',
  grain customer_sk,
  audits (
    not_null(columns = [customer_sk, customer_id, customer_unique_id]),
    unique_values(columns = [customer_sk, customer_id])
  )
);

SELECT
  @surrogate_key(customer_id) AS customer_sk,
  customer_id,
  customer_unique_id,
  customer_zip_code_prefix,
  customer_city,
  customer_state,
  @br_macro_region(customer_state) AS customer_region
FROM olist_silver.slv_customers