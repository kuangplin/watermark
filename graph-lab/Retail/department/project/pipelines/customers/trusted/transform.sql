-- Preserve immutable records.
SELECT DISTINCT
    customer_id,
    tier
FROM raw_customers;
