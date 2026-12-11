CREATE TABLE pickups_revisions (
    ref TEXT NOT NULL CHECK(length(ref) BETWEEN 1 AND 80),
    revision INTEGER NOT NULL CHECK(revision > 0),
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    prior INTEGER,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    team TEXT NOT NULL CHECK(length(team) BETWEEN 1 AND 400),
    safe_cm INTEGER NOT NULL CHECK (safe_cm BETWEEN 1 AND 600),
    max_weight_kg INTEGER NOT NULL CHECK (max_weight_kg BETWEEN 1 AND 300),
    handling TEXT NOT NULL,
    in_door INTEGER NOT NULL CHECK (in_door IN (0,1)),
    lots_ref TEXT NOT NULL,
    lots_revision INTEGER NOT NULL,
    calendar_slots_ref TEXT NOT NULL,
    calendar_slots_revision INTEGER NOT NULL,
    PRIMARY KEY (ref, revision),
    CHECK (prior IS NULL OR prior = revision - 1),
    FOREIGN KEY (ref, prior) REFERENCES pickups_revisions (ref, revision),
    FOREIGN KEY (lots_ref,lots_revision) REFERENCES lots_revisions (ref, revision),
    FOREIGN KEY (calendar_slots_ref,calendar_slots_revision) REFERENCES calendar_slots_revisions (ref, revision)
);
CREATE INDEX pickups_unwithdrawn_reference ON pickups_revisions (ref, revision DESC)
    WHERE withdrawn=0;
CREATE INDEX pickups_by_timestamp ON pickups_revisions (recorded_at, ref, revision);
CREATE VIEW pickups_current AS
    SELECT r.* FROM pickups_revisions AS r
    WHERE r.revision = (
        SELECT MAX(v.revision) FROM pickups_revisions AS v WHERE v.ref=r.ref
    );


CREATE TABLE collection_permits (
    permit TEXT PRIMARY KEY CHECK(length(permit)=24),
    lot TEXT NOT NULL,
    holder TEXT NOT NULL,
    day TEXT NOT NULL,
    handoff TEXT NOT NULL,
    lot_revision INTEGER NOT NULL,
    calendar TEXT NOT NULL,
    canceled INTEGER NOT NULL CHECK(canceled IN (0,1)),
    FOREIGN KEY(lot,lot_revision) REFERENCES lots_revisions(ref,revision)
);
CREATE UNIQUE INDEX one_collection_per_lot ON collection_permits(lot) WHERE canceled=0;
CREATE INDEX depot_staffing_usage ON collection_permits(calendar,day) WHERE canceled=0;
CREATE TABLE blocked_furniture (
    lot TEXT PRIMARY KEY,
    notice TEXT NOT NULL CHECK(length(notice)>0)
);
