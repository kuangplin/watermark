-- Keep the latest revision of each return line, breaking revision ties by update time.
SELECT
    store,
    return_id,
    line_no,
    product,
    quantity,
    revision,
    updated_at
FROM raw_store_returns
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY store, return_id, line_no
    ORDER BY revision DESC, updated_at DESC
) = 1;
