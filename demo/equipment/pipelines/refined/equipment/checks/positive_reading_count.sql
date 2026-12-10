-- Flag sites with no readings in the published summary.
SELECT site
FROM refined_equipment
WHERE reading_count < 1;
