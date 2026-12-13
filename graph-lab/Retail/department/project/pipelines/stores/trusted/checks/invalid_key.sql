-- Reject sentinel keys.
SELECT *
FROM trusted_stores
WHERE store_id = 'INVALID';
