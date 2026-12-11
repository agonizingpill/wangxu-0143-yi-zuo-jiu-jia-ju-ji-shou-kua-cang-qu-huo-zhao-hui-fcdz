CREATE TABLE calendar_slots_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 1 AND 7),
    opening INTEGER NOT NULL CHECK (opening BETWEEN 0 AND 1439),
    finish INTEGER NOT NULL CHECK (finish BETWEEN 1 AND 1440),
    slots INTEGER NOT NULL CHECK (slots BETWEEN 1 AND 24),
    window_size INTEGER NOT NULL CHECK (window_size BETWEEN 1 AND 1440),
    booking_kind TEXT NOT NULL,
    depots_ref TEXT NOT NULL,
    depots_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES calendar_slots_revisions (ref, revision),
    FOREIGN KEY (depots_ref,depots_revision) REFERENCES depots_revisions (ref, revision)
);
CREATE INDEX calendar_slots_unwithdrawn_reference ON calendar_slots_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX calendar_slots_by_timestamp ON calendar_slots_revisions (recorded_at, ref, revision);
CREATE VIEW calendar_slots_current AS
    SELECT r.* FROM calendar_slots_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM calendar_slots_revisions AS v WHERE v.ref=r.ref
    );
