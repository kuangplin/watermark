-- Total the current returned quantities for each store and product.
SELECT
    store,
    product,
    CAST(SUM(quantity) AS BIGINT) AS total_units
FROM trusted_store_returns
GROUP BY store, product;
