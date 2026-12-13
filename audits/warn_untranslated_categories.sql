AUDIT (
  name warn_untranslated_categories,
  blocking FALSE
);

SELECT
  product_id,
  product_category_name,
  product_category_name_english
FROM @this_model
WHERE
  product_category_name <> 'uncategorized'
  AND product_category_name = product_category_name_english