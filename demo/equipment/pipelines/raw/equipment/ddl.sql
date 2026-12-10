-- Create raw_equipment with the column types and nullability approved for this layer.
CREATE TABLE IF NOT EXISTS "raw_equipment" (
    "reading_id" VARCHAR NOT NULL,
    "site" VARCHAR NOT NULL,
    "temperature" BIGINT NOT NULL
);
