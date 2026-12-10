SELECT
    site,
    COUNT(DISTINCT reading_id) AS reading_count,
    MAX(temperature) AS peak_temp
FROM trusted_equipment
GROUP BY site;
