-- Preserve immutable records.
SELECT DISTINCT
    receipt_id,
    customer_id,
    store_id,
    sold
FROM trusted_receipts;
