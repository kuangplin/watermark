-- Create refined_equipment with the column types and nullability approved for this layer.
CREATE TABLE IF NOT EXISTS "refined_equipment" (
    "site" VARCHAR NOT NULL,
    "reading_count" BIGINT NOT NULL,
    "peak_temp" BIGINT NOT NULL
);
