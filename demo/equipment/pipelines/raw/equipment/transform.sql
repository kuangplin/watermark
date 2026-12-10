-- Copy approved source fields into raw_equipment in contract order.
SELECT
    "reading_id",
    "site",
    "temperature"
FROM "incoming_equipment";
