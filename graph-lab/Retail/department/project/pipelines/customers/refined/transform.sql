-- Preserve immutable records.
SELECT DISTINCT
    customer_id,
    tier
FROM trusted_customers;
