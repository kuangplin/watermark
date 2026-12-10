SELECT "site"
FROM "published_equipment"
GROUP BY "site"
HAVING COUNT(*) > 1;
