-- Find rows missing required source fields.
SELECT *
FROM "raw_store_returns"
WHERE
    "store" IS NULL
    OR "return_id" IS NULL
    OR "line_no" IS NULL
    OR "product" IS NULL
    OR "quantity" IS NULL
    OR "revision" IS NULL
    OR "updated_at" IS NULL;
