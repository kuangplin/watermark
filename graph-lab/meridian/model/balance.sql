-- Stock is a balance. Use the last common close and keep one record per location and product.
SELECT n.snapshot_id, n.snapshot_day, p.category, s.store_name, n.on_hand,
       CASE WHEN n.on_hand = 0 THEN 1 ELSE 0 END AS empty_location
FROM refined_stock n
JOIN refined_products p ON n.product_id = p.product_id
JOIN refined_stores s ON n.store_id = s.store_id
WHERE n.snapshot_day = (SELECT max(snapshot_day) FROM refined_stock)
