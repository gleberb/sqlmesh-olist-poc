MODEL (
  name olist_silver.slv_products,
  kind FULL,
  cron '@daily',
  grain product_id,
  audits (
    not_null(columns = [product_id, product_category_name, product_category_name_english]),
    unique_values(columns = [product_id]),
    warn_untranslated_categories
  )
);

SELECT
  TRIM(p.product_id::TEXT) AS product_id,
  COALESCE(NULLIF(TRIM(p.product_category_name::TEXT), ''), 'uncategorized') AS product_category_name,
  COALESCE(
    NULLIF(TRIM(t.product_category_name_english::TEXT), ''),
    NULLIF(TRIM(p.product_category_name::TEXT), ''),
    'uncategorized'
  ) AS product_category_name_english,
  TRY_CAST(p.product_name_lenght AS INT) AS product_name_length,
  TRY_CAST(p.product_description_lenght AS INT) AS product_description_length,
  TRY_CAST(p.product_photos_qty AS INT) AS product_photos_qty,
  TRY_CAST(p.product_weight_g AS DOUBLE) AS product_weight_g,
  TRY_CAST(p.product_length_cm AS DOUBLE) AS product_length_cm,
  TRY_CAST(p.product_height_cm AS DOUBLE) AS product_height_cm,
  TRY_CAST(p.product_width_cm AS DOUBLE) AS product_width_cm,
  p._ingested_at
FROM olist_bronze.brz_products AS p
LEFT JOIN olist_seeds.seed_category_translation AS t
  ON TRIM(p.product_category_name::TEXT) = TRIM(t.product_category_name::TEXT)
WHERE
  NOT p.product_id IS NULL
QUALIFY
  ROW_NUMBER() OVER (PARTITION BY TRIM(p.product_id::TEXT) ORDER BY p._ingested_at DESC) = 1