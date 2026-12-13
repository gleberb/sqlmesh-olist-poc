MODEL (
  name olist_gold.dim_sellers,
  kind FULL,
  cron '@daily',
  grain seller_sk,
  audits (
    not_null(columns = [seller_sk, seller_id, valid_from]),
    unique_values(columns = [seller_sk])
  )
);

SELECT
  @surrogate_key(seller_id, valid_from) AS seller_sk,
  seller_id,
  seller_zip_code_prefix,
  seller_city,
  seller_state,
  @br_macro_region(seller_state) AS seller_region,
  valid_from,
  valid_to,
  valid_to IS NULL AS is_current
FROM olist_silver.slv_sellers_scd2