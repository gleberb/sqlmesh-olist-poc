MODEL (
  name olist_gold.dim_products,
  kind FULL,
  cron '@daily',
  grain product_sk,
  audits (
    not_null(columns = [product_sk, product_id]),
    unique_values(columns = [product_sk, product_id])
  )
);

SELECT
  @surrogate_key(product_id) AS product_sk,
  product_id,
  product_category_name,
  product_category_name_english,
  product_name_length,
  product_description_length,
  product_photos_qty,
  product_weight_g,
  product_length_cm,
  product_height_cm,
  product_width_cm
FROM olist_silver.slv_products