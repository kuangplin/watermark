-- Reconcile published totals with current return lines, including missing store and product pairs.
WITH expected AS (
    SELECT
        store,
        product,
        SUM(quantity) AS expected_units
    FROM trusted_store_returns
    GROUP BY store, product
)

SELECT
    expected.expected_units,
    actual.total_units
FROM expected
FULL OUTER JOIN refined_store_returns AS actual USING (store, product)
WHERE expected.expected_units IS DISTINCT FROM actual.total_units;
