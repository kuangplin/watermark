SELECT store_id, business_date, count(*) AS sale_count, sum(amount_cents) AS total_cents
FROM trusted_sales
GROUP BY store_id, business_date
