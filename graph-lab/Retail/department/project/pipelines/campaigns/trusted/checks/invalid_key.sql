-- Reject sentinel keys.
SELECT *
FROM trusted_campaigns
WHERE campaign_id = 'INVALID';
