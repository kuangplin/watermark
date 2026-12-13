-- Keep one copy of each immutable event.
SELECT DISTINCT
    event_id,
    store,
    product,
    quantity
FROM raw_inventory;
