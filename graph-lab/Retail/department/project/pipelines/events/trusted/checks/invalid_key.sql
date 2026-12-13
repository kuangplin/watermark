-- Reject sentinel keys.
SELECT *
FROM trusted_events
WHERE event_id = 'INVALID';
