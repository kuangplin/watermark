-- A shared line contributes its declared share to each offer. Never count it once per offer.
SELECT a.allocation_id, s.line_id, s.receipt_id, s.sold, s.week_id, s.channel,
       s.category, s.tier_at_sale, s.audience, e.event_id, e.event_name, p.promo_name,
       a.weight_pct, (s.gross - s.discount - s.credit) * a.weight_pct * 0.01 AS allocated,
       s.discount * a.weight_pct * 0.01 AS offer_discount
FROM refined_allocations a
JOIN model_sales s ON a.line_id = s.line_id
JOIN refined_campaigns c ON a.campaign_id = c.campaign_id
JOIN refined_events e ON c.event_id = e.event_id AND s.sold BETWEEN e.starts AND e.ends
JOIN refined_promotions p ON c.promo_id = p.promo_id
