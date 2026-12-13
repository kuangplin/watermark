-- Preserve immutable records.
SELECT DISTINCT
    line_id,
    receipt_id,
    product_id,
    campaign_id,
    units,
    gross,
    discount
FROM trusted_purchases;
