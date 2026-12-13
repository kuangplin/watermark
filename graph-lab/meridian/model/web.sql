-- Preserve visits without carts. Two visitor IDs can belong to one customer.
WITH basket AS (
    SELECT visit_id, sum(items_added) AS added FROM refined_carts GROUP BY visit_id
)
SELECT v.visit_id, v.device, v.visited, d.week_id, i.customer_id, v.converted,
       coalesce(b.added,0) AS added, CASE WHEN b.added > 0 THEN 1 ELSE 0 END AS has_cart
FROM refined_visits v
JOIN refined_identities i ON v.visitor_id = i.visitor_id
JOIN refined_fiscal_days d ON v.visited = d.day_id
LEFT JOIN basket b ON v.visit_id = b.visit_id
