-- Create refined_store_returns with the column types and nullability approved for this layer.
CREATE TABLE IF NOT EXISTS "refined_store_returns" (
    "store" VARCHAR NOT NULL,
    "product" VARCHAR NOT NULL,
    "total_units" BIGINT NOT NULL
);
