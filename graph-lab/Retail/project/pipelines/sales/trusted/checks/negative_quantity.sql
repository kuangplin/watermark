-- Reject negative quantities.
SELECT *
FROM trusted_sales
WHERE quantity < 0;
