-- Find rows with missing required fields or duplicate keys.
SELECT *
FROM "refined_equipment"
QUALIFY
    "site" IS NULL
    OR "reading_count" IS NULL
    OR "peak_temp" IS NULL
    OR COUNT(*) OVER (PARTITION BY "site") > 1;
