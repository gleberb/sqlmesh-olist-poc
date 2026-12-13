AUDIT (
  name assert_positive_item_amounts,
  blocking TRUE
);

SELECT
  order_id,
  order_item_id,
  price,
  freight_value,
  total_item_amount
FROM @this_model
WHERE
  price < 0 OR freight_value < 0 OR total_item_amount <= 0