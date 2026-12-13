-- A refund belongs to its desk and posting day. The sale channel remains separately available.
SELECT r.refund_id, r.line_id, r.posted, d.week_id, r.amount, s.channel, s.category,
       t.return_channel, st.store_name, CASE WHEN r.posted > s.sold THEN 1 ELSE 0 END AS after_sale
FROM refined_refunds r
JOIN model_sales s ON r.line_id = s.line_id
JOIN refined_fiscal_days d ON r.posted = d.day_id
JOIN refined_return_desks t ON r.refund_id = t.refund_id
JOIN refined_stores st ON t.store_id = st.store_id
