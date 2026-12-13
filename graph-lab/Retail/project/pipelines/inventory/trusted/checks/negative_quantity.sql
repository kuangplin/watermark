-- Reject negative quantities.
SELECT *
FROM trusted_inventory
WHERE quantity < 0;
