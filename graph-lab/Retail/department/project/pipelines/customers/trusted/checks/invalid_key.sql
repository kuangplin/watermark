-- Reject sentinel keys.
SELECT *
FROM trusted_customers
WHERE customer_id = 'INVALID';
