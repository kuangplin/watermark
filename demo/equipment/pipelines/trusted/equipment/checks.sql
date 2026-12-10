-- Find rows with missing required fields or duplicate keys.
SELECT *
FROM "trusted_equipment"
QUALIFY
    "reading_id" IS NULL
    OR "site" IS NULL
    OR "temperature" IS NULL
    OR COUNT(*) OVER (PARTITION BY "reading_id") > 1;
