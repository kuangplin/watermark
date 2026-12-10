CREATE TABLE IF NOT EXISTS "trusted_store_returns" (
    "store" VARCHAR NOT NULL,
    "return_id" BIGINT NOT NULL,
    "line_no" BIGINT NOT NULL,
    "product" VARCHAR NOT NULL,
    "quantity" BIGINT NOT NULL,
    "revision" BIGINT NOT NULL,
    "updated_at" BIGINT NOT NULL
);
