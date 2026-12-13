-- Reject sentinel keys.
SELECT *
FROM trusted_refunds
WHERE refund_id = 'INVALID';
