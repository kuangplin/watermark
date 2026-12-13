-- Preserve immutable records.
SELECT DISTINCT
    receipt_id,
    customer_id,
    store_id,
    sold
FROM raw_receipts;
