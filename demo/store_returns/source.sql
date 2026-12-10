-- Capture return-line revisions and retain the committed changes for incremental extraction.
PRAGMA foreign_keys = ON;

CREATE TABLE return_headers (
    store TEXT NOT NULL,
    return_id INTEGER NOT NULL,
    PRIMARY KEY (store, return_id)
) STRICT;

CREATE TABLE return_lines (
    store TEXT NOT NULL,
    return_id INTEGER NOT NULL,
    line_no INTEGER NOT NULL,
    product TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (store, return_id, line_no),
    FOREIGN KEY (store, return_id) REFERENCES return_headers (store, return_id)
) STRICT;

CREATE TABLE return_changes (
    change_id INTEGER PRIMARY KEY AUTOINCREMENT,
    store TEXT NOT NULL,
    return_id INTEGER NOT NULL,
    line_no INTEGER NOT NULL,
    product TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;

CREATE TABLE return_feed_state (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    retention_floor INTEGER NOT NULL CHECK (retention_floor >= 0)
) STRICT;

INSERT INTO
    return_feed_state
VALUES
    (1, 0);

CREATE TRIGGER log_return_insert AFTER INSERT ON return_lines BEGIN
INSERT INTO
    return_changes (
        store,
        return_id,
        line_no,
        product,
        quantity,
        revision,
        updated_at
    )
VALUES
    (
        NEW.store,
        NEW.return_id,
        NEW.line_no,
        NEW.product,
        NEW.quantity,
        NEW.revision,
        NEW.updated_at
    );

END;

CREATE TRIGGER log_return_update AFTER
UPDATE ON return_lines BEGIN
INSERT INTO
    return_changes (
        store,
        return_id,
        line_no,
        product,
        quantity,
        revision,
        updated_at
    )
VALUES
    (
        NEW.store,
        NEW.return_id,
        NEW.line_no,
        NEW.product,
        NEW.quantity,
        NEW.revision,
        NEW.updated_at
    );

END;

CREATE TRIGGER preserve_line_identity BEFORE
UPDATE ON return_lines WHEN (OLD.store, OLD.return_id, OLD.line_no) <> (NEW.store, NEW.return_id, NEW.line_no) BEGIN
SELECT
    RAISE (ABORT, 'return line identity is immutable');

END;

CREATE TRIGGER cancel_explicitly BEFORE DELETE ON return_lines BEGIN
SELECT
    RAISE (
        ABORT,
        'cancel a return line with a quantity-zero revision'
    );

END;

CREATE TRIGGER immutable_return_change BEFORE
UPDATE ON return_changes BEGIN
SELECT
    RAISE (ABORT, 'change rows are immutable');

END;

CREATE TRIGGER retain_unexpired_changes BEFORE DELETE ON return_changes WHEN OLD.change_id > (
    SELECT
        retention_floor
    FROM
        return_feed_state
    WHERE
        singleton = 1
) BEGIN
SELECT
    RAISE (
        ABORT,
        'advance retention_floor to expire a prefix'
    );

END;

CREATE TRIGGER valid_retention_floor BEFORE
UPDATE ON return_feed_state WHEN NEW.retention_floor < OLD.retention_floor
OR NEW.retention_floor > COALESCE(
    (
        SELECT
            seq
        FROM
            sqlite_sequence
        WHERE
            name = 'return_changes'
    ),
    0
) BEGIN
SELECT
    RAISE (
        ABORT,
        'retention floor must advance within committed change IDs'
    );

END;

CREATE TRIGGER expire_return_changes AFTER
UPDATE OF retention_floor ON return_feed_state BEGIN
DELETE FROM return_changes
WHERE
    change_id <= NEW.retention_floor;

END;

CREATE TRIGGER preserve_feed_state BEFORE DELETE ON return_feed_state BEGIN
SELECT
    RAISE (ABORT, 'retention state is required');

END;

-- Keep late observations in extraction order while retaining the winning
-- current state for a future coordinated bootstrap.
CREATE TRIGGER log_late_revision BEFORE
UPDATE ON return_lines WHEN (OLD.store, OLD.return_id, OLD.line_no) = (NEW.store, NEW.return_id, NEW.line_no)
AND (NEW.revision, NEW.updated_at) < (OLD.revision, OLD.updated_at) BEGIN
INSERT INTO
    return_changes (
        store,
        return_id,
        line_no,
        product,
        quantity,
        revision,
        updated_at
    )
VALUES
    (
        NEW.store,
        NEW.return_id,
        NEW.line_no,
        NEW.product,
        NEW.quantity,
        NEW.revision,
        NEW.updated_at
    );

SELECT
    RAISE (IGNORE);

END;
