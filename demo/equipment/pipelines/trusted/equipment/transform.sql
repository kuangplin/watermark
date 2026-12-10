-- Collapse repeated observations of the same equipment reading.
SELECT DISTINCT
    reading_id,
    site,
    temperature
FROM raw_equipment;
