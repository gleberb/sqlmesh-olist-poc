MODEL (
  name olist_silver.slv_sellers_scd2,
  kind SCD_TYPE_2_BY_COLUMN (
    unique_key seller_id,
    columns [seller_zip_code_prefix, seller_city, seller_state],
    valid_from_name valid_from,
    valid_to_name valid_to
  ),
  cron '@daily',
  grain (seller_id, valid_from),
  audits (
    not_null(columns = [seller_id, seller_state, valid_from]),
    unique_combination_of_columns(columns = [seller_id, valid_from])
  )
);

SELECT
  TRIM(seller_id::TEXT) AS seller_id,
  LPAD(TRIM(seller_zip_code_prefix::TEXT), 5, '0') AS seller_zip_code_prefix,
  UPPER(TRIM(seller_city::TEXT)) AS seller_city,
  UPPER(TRIM(seller_state::TEXT)) AS seller_state
FROM olist_bronze.brz_sellers
WHERE
  NOT seller_id IS NULL
QUALIFY
  ROW_NUMBER() OVER (
    PARTITION BY TRIM(seller_id::TEXT)
    ORDER BY _ingested_at DESC, seller_zip_code_prefix, seller_city, seller_state
  ) = 1