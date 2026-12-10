-- Find rows with missing required fields or duplicate keys.
SELECT *
FROM "refined_store_returns"
QUALIFY
    "store" IS NULL
    OR "product" IS NULL
    OR "total_units" IS NULL
    OR COUNT(*) OVER (PARTITION BY "store", "product") > 1;
