-- Count one sale once. Collapse the credits before joining any descriptive tables.
WITH credits AS (
    SELECT line_id, sum(amount) AS refunded
    FROM refined_refunds
    GROUP BY line_id
)
SELECT p.line_id, r.receipt_id, r.customer_id, p.product_id, r.sold, f.week_id,
       ch.channel, ch.delivery_method, s.store_name, g.region_name, pr.category,
       d.department_name, b.brand_name, m.tier_at_sale, seg.segment_name,
       CASE WHEN m.tier_at_sale = 'Guest' THEN 'Guest' ELSE 'Member' END AS audience,
       p.gross, p.discount, p.units, coalesce(c.refunded, 0) AS credit,
       p.units * k.unit_cost AS cost_of_goods,
       CASE WHEN r.sold = seg.first_order THEN r.customer_id END AS new_buyer
FROM refined_purchases p
JOIN refined_receipts r ON p.receipt_id = r.receipt_id
JOIN refined_fiscal_days f ON r.sold = f.day_id AND f.is_closed = 1
JOIN refined_products pr ON p.product_id = pr.product_id
JOIN refined_stores s ON r.store_id = s.store_id
JOIN refined_fulfillment ch ON r.receipt_id = ch.receipt_id
JOIN refined_segments seg ON r.customer_id = seg.customer_id
JOIN refined_membership m ON r.customer_id = m.customer_id AND r.sold >= m.valid_from AND r.sold < m.valid_to
JOIN refined_costs k ON p.product_id = k.product_id AND r.sold >= k.valid_from AND r.sold < k.valid_to
JOIN refined_territories t ON r.store_id = t.store_id AND r.sold >= t.valid_from AND r.sold < t.valid_to
JOIN refined_regions g ON t.region_id = g.region_id
JOIN refined_assortment a ON p.product_id = a.product_id AND r.sold >= a.valid_from AND r.sold < a.valid_to
JOIN refined_departments d ON a.department_id = d.department_id
JOIN refined_brands b ON a.brand_id = b.brand_id
LEFT JOIN credits c ON p.line_id = c.line_id
