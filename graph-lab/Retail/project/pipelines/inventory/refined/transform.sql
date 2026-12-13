-- Sum quantities per store and product.
SELECT
    store,
    product,
    CAST(SUM(quantity) AS BIGINT) AS total_units
FROM trusted_inventory
GROUP BY store, product;
