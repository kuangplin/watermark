SELECT
    store,
    product,
    CAST(SUM(quantity) AS BIGINT) AS total_units
FROM trusted_store_returns
GROUP BY store, product;
