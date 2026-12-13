-- Preserve immutable records.
SELECT DISTINCT
    product_id,
    category
FROM trusted_products;
