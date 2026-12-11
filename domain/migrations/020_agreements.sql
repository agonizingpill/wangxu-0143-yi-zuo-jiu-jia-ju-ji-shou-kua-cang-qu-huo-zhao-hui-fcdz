CREATE TABLE agreements_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    client TEXT NOT NULL CHECK(length(client) BETWEEN 1 AND 400),
    minimum_price INTEGER NOT NULL CHECK (minimum_price BETWEEN 1 AND 1000000),
    sale_allowed INTEGER NOT NULL CHECK (sale_allowed IN (0,1)),
    agreement_state TEXT NOT NULL,
    venue TEXT NOT NULL,
    depots_ref TEXT NOT NULL,
    depots_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES agreements_revisions (ref, revision),
    FOREIGN KEY (depots_ref,depots_revision) REFERENCES depots_revisions (ref, revision)
);
CREATE INDEX agreements_unwithdrawn_reference ON agreements_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX agreements_by_timestamp ON agreements_revisions (recorded_at, ref, revision);
CREATE VIEW agreements_current AS
    SELECT r.* FROM agreements_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM agreements_revisions AS v WHERE v.ref=r.ref
    );
