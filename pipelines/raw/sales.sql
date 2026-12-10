CREATE TABLE IF NOT EXISTS raw_sales (
    delivery_id UUID, source_row INTEGER, store_id VARCHAR, sale_id VARCHAR,
    business_date DATE, amount_cents BIGINT
)
