-- Reject sentinel keys.
SELECT *
FROM trusted_products
WHERE product_id = 'INVALID';
