CREATE TABLE lots_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    category TEXT NOT NULL CHECK(length(category) BETWEEN 1 AND 400),
    material TEXT NOT NULL CHECK(length(material) BETWEEN 1 AND 400),
    length_cm INTEGER NOT NULL CHECK (length_cm BETWEEN 1 AND 1000),
    depth_cm INTEGER NOT NULL CHECK (depth_cm BETWEEN 1 AND 600),
    ask INTEGER NOT NULL CHECK (ask BETWEEN 1 AND 1000000),
    transfer_width INTEGER NOT NULL CHECK (transfer_width BETWEEN 1 AND 1000),
    label TEXT NOT NULL,
    agreements_ref TEXT NOT NULL,
    agreements_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES lots_revisions (ref, revision),
    FOREIGN KEY (agreements_ref,agreements_revision) REFERENCES agreements_revisions (ref, revision)
);
CREATE INDEX lots_unwithdrawn_reference ON lots_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX lots_by_timestamp ON lots_revisions (recorded_at, ref, revision);
CREATE VIEW lots_current AS
    SELECT r.* FROM lots_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM lots_revisions AS v WHERE v.ref=r.ref
    );
