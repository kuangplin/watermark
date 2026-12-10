-- Copy approved source fields into raw_store_returns in contract order.
SELECT
    "store",
    "return_id",
    "line_no",
    "product",
    "quantity",
    "revision",
    "updated_at"
FROM "incoming_store_returns";
