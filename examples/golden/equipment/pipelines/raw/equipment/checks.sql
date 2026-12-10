SELECT *
FROM "raw_equipment"
WHERE "reading_id" IS NULL OR "site" IS NULL OR "temperature" IS NULL;
