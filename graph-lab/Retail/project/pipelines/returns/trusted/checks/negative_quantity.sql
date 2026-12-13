-- Reject negative quantities.
SELECT *
FROM trusted_returns
WHERE quantity < 0;
