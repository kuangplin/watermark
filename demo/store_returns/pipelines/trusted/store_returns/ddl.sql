-- Create trusted_store_returns with the column types and nullability approved for this layer.
CREATE TABLE IF NOT EXISTS "trusted_store_returns" (
    "store" VARCHAR NOT NULL,
    "return_id" BIGINT NOT NULL,
    "line_no" BIGINT NOT NULL,
    "product" VARCHAR NOT NULL,
    "quantity" BIGINT NOT NULL,
    "revision" BIGINT NOT NULL,
    "updated_at" BIGINT NOT NULL
);
