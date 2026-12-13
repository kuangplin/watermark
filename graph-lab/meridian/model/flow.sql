-- Movements are flows. Signed changes can be accumulated over the interval.
SELECT m.movement_id, p.category, s.store_name, d.week_id, m.quantity
FROM refined_movements m
JOIN refined_products p ON m.product_id = p.product_id
JOIN refined_stores s ON m.store_id = s.store_id
JOIN refined_fiscal_days d ON m.moved = d.day_id
