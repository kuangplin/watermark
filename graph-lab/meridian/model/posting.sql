-- Compare policies at a common day grain. A refund may post on a day with no sales.
WITH charges AS (
    SELECT sold, sum(gross - discount) AS charged FROM model_sales GROUP BY sold
), settlements AS (
    SELECT posted, sum(amount) AS refunded FROM refined_refunds GROUP BY posted
)
SELECT d.day_id, d.week_id, coalesce(c.charged, 0) AS charged, coalesce(r.refunded, 0) AS refunded
FROM refined_fiscal_days d
LEFT JOIN charges c ON d.day_id = c.sold
LEFT JOIN settlements r ON d.day_id = r.posted
