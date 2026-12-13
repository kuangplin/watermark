-- Reject sentinel keys.
SELECT *
FROM trusted_purchases
WHERE line_id = 'INVALID';
