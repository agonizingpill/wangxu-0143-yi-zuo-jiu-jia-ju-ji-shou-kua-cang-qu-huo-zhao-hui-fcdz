CREATE TABLE depots_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    branch TEXT NOT NULL CHECK(length(branch) BETWEEN 1 AND 400),
    street_km INTEGER NOT NULL CHECK (street_km BETWEEN 0 AND 2000),
    gate_cm INTEGER NOT NULL CHECK (gate_cm BETWEEN 40 AND 600),
    vehicle_class TEXT NOT NULL,
    depot_name TEXT NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES depots_revisions (ref, revision)
);
CREATE INDEX depots_unwithdrawn_reference ON depots_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX depots_by_timestamp ON depots_revisions (recorded_at, ref, revision);
CREATE VIEW depots_current AS
    SELECT r.* FROM depots_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM depots_revisions AS v WHERE v.ref=r.ref
    );
