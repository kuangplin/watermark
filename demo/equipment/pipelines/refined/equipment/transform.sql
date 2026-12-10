-- Publish the number of distinct readings and peak temperature for each site.
SELECT
    site,
    COUNT(DISTINCT reading_id) AS reading_count,
    MAX(temperature) AS peak_temp
FROM trusted_equipment
GROUP BY site;
