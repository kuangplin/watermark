-- Preserve immutable records.
SELECT DISTINCT
    event_id,
    event_name,
    starts,
    ends
FROM trusted_events;
