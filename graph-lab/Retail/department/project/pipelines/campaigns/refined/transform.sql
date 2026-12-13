-- Preserve immutable records.
SELECT DISTINCT
    campaign_id,
    promo_id,
    event_id
FROM trusted_campaigns;
