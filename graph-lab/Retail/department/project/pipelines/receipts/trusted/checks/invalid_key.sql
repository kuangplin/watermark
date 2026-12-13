-- Reject sentinel keys.
SELECT *
FROM trusted_receipts
WHERE receipt_id = 'INVALID';
