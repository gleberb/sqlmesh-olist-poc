AUDIT (
  name warn_fact_sales_orphan_keys,
  blocking FALSE
);

/* Fact rows whose surrogate keys do not exist in the dimensions (the fact falls back */ /* to a hashed key when the dimension row is missing, which would otherwise go unnoticed). */
SELECT
  f.sales_sk,
  f.order_id,
  f.order_item_id
FROM @this_model AS f
LEFT JOIN olist_gold.dim_customers AS dc
  ON f.customer_sk = dc.customer_sk
LEFT JOIN olist_gold.dim_products AS dp
  ON f.product_sk = dp.product_sk
LEFT JOIN olist_gold.dim_sellers AS ds
  ON f.seller_sk = ds.seller_sk
WHERE
  dc.customer_sk IS NULL OR dp.product_sk IS NULL OR ds.seller_sk IS NULL