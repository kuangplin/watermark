-- Preserve immutable records.
SELECT DISTINCT
    refund_id,
    line_id,
    posted,
    amount
FROM trusted_refunds;
