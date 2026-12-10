-- Find rows with missing required fields or duplicate keys.
SELECT *
FROM "trusted_store_returns"
QUALIFY
    "store" IS NULL
    OR "return_id" IS NULL
    OR "line_no" IS NULL
    OR "product" IS NULL
    OR "quantity" IS NULL
    OR "revision" IS NULL
    OR "updated_at" IS NULL
    OR COUNT(*) OVER (PARTITION BY "store", "return_id", "line_no") > 1;
