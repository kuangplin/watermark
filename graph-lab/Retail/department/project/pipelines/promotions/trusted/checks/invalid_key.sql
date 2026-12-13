-- Reject sentinel keys.
SELECT *
FROM trusted_promotions
WHERE promo_id = 'INVALID';
