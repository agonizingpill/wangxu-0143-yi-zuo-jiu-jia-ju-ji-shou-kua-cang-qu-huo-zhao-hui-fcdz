-- 石湾仓周四 10:00-10:30 装车派工：工位任务、工人、请假、派工与门口放行。
-- 同一时段内一名工人只能有一条 active 派工；一件单人货只需要一人，
-- 大柜按 required_workers=2 计入足额人手。

CREATE TABLE IF NOT EXISTS loading_workers (
    name TEXT PRIMARY KEY CHECK(length(name) BETWEEN 1 AND 80),
    display_name TEXT NOT NULL CHECK(length(display_name) BETWEEN 1 AND 120),
    day TEXT NOT NULL CHECK(length(day)=10),
    start_minute INTEGER NOT NULL CHECK(start_minute BETWEEN 0 AND 1439),
    finish_minute INTEGER NOT NULL CHECK(finish_minute BETWEEN 1 AND 1440),
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS loading_tasks (
    ref TEXT PRIMARY KEY CHECK(length(ref) BETWEEN 1 AND 80),
    day TEXT NOT NULL CHECK(length(day)=10),
    task_name TEXT NOT NULL CHECK(length(task_name) BETWEEN 1 AND 200),
    kind TEXT NOT NULL CHECK(length(kind) BETWEEN 1 AND 40),
    category TEXT NOT NULL DEFAULT '',
    item_ref TEXT NOT NULL DEFAULT '',
    lot_ref TEXT NOT NULL DEFAULT '',
    station_ref TEXT NOT NULL DEFAULT '',
    workstation TEXT NOT NULL DEFAULT '',
    buyer TEXT NOT NULL DEFAULT '',
    application_ref TEXT NOT NULL DEFAULT '',
    permit_ref TEXT NOT NULL DEFAULT '',
    required_workers INTEGER NOT NULL CHECK(required_workers BETWEEN 1 AND 8),
    duration_minutes INTEGER NOT NULL DEFAULT 30 CHECK(duration_minutes BETWEEN 1 AND 480),
    start_minute INTEGER NOT NULL DEFAULT 600 CHECK(start_minute BETWEEN 0 AND 1439),
    finish_minute INTEGER NOT NULL DEFAULT 630 CHECK(finish_minute BETWEEN 1 AND 1440),
    priority INTEGER NOT NULL DEFAULT 50 CHECK(priority BETWEEN 0 AND 100000),
    urgency TEXT NOT NULL DEFAULT '',
    deadline_minute INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS loading_tasks_day_priority
    ON loading_tasks(day, priority, ref);
CREATE INDEX IF NOT EXISTS loading_tasks_station
    ON loading_tasks(station_ref);
CREATE INDEX IF NOT EXISTS loading_tasks_lot
    ON loading_tasks(lot_ref);
CREATE INDEX IF NOT EXISTS loading_tasks_application
    ON loading_tasks(application_ref);

CREATE TABLE IF NOT EXISTS worker_leave_records (
    ref TEXT PRIMARY KEY CHECK(length(ref) BETWEEN 1 AND 120),
    worker_name TEXT NOT NULL CHECK(length(worker_name) BETWEEN 1 AND 80),
    day TEXT NOT NULL CHECK(length(day)=10),
    reason TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'operator' CHECK(length(source) BETWEEN 1 AND 80),
    digest TEXT NOT NULL,
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(worker_name, day, digest)
);

CREATE INDEX IF NOT EXISTS worker_leave_day_worker
    ON worker_leave_records(day, worker_name, withdrawn);

CREATE TABLE IF NOT EXISTS loading_plans (
    plan_ref TEXT NOT NULL CHECK(length(plan_ref) BETWEEN 1 AND 120),
    revision INTEGER NOT NULL CHECK(revision > 0),
    day TEXT NOT NULL CHECK(length(day)=10),
    shift_start INTEGER NOT NULL,
    shift_finish INTEGER NOT NULL,
    policy TEXT NOT NULL DEFAULT 'shiwan_boat_first',
    state_digest TEXT NOT NULL CHECK(length(state_digest)=64),
    status TEXT NOT NULL CHECK(status IN ('current','superseded')),
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(plan_ref, revision)
);

CREATE INDEX IF NOT EXISTS loading_plans_current
    ON loading_plans(plan_ref, revision DESC);

CREATE TABLE IF NOT EXISTS loading_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_ref TEXT NOT NULL,
    plan_revision INTEGER NOT NULL,
    day TEXT NOT NULL CHECK(length(day)=10),
    task_ref TEXT NOT NULL,
    worker_name TEXT NOT NULL CHECK(length(worker_name) BETWEEN 1 AND 80),
    start_minute INTEGER NOT NULL,
    finish_minute INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK(status IN ('active','superseded','canceled')),
    assignment_key TEXT NOT NULL UNIQUE CHECK(length(assignment_key)>=16),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(task_ref) REFERENCES loading_tasks(ref),
    FOREIGN KEY(plan_ref, plan_revision) REFERENCES loading_plans(plan_ref, revision)
);

-- 同一工人在同一时段只能有一条现行派工。
CREATE UNIQUE INDEX IF NOT EXISTS loading_active_worker_slot
    ON loading_assignments(worker_name, day, start_minute, finish_minute)
    WHERE status='active';

-- 同一工人不能在同一现行任务中重复挂名。
CREATE UNIQUE INDEX IF NOT EXISTS loading_active_task_worker
    ON loading_assignments(task_ref, worker_name)
    WHERE status='active';

CREATE INDEX IF NOT EXISTS loading_assignments_task
    ON loading_assignments(task_ref, status);
CREATE INDEX IF NOT EXISTS loading_assignments_worker
    ON loading_assignments(worker_name, status, day);

CREATE TABLE IF NOT EXISTS gate_release_decisions (
    day TEXT NOT NULL CHECK(length(day)=10),
    task_ref TEXT NOT NULL,
    plan_ref TEXT NOT NULL,
    plan_revision INTEGER NOT NULL,
    required_workers INTEGER NOT NULL,
    staffing_count INTEGER NOT NULL CHECK(staffing_count >= 0),
    assigned_workers_json TEXT NOT NULL,
    application_ref TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('released','waiting_next_shift')),
    reason_code TEXT NOT NULL,
    decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(day, task_ref),
    FOREIGN KEY(task_ref) REFERENCES loading_tasks(ref)
);

CREATE INDEX IF NOT EXISTS gate_decisions_status
    ON gate_release_decisions(day, status);

-- 工位查验热路径：十件货的当班人手一次聚合即可读齐。
CREATE VIEW IF NOT EXISTS workstation_staffing_current AS
SELECT
    t.ref AS task_ref,
    t.day,
    t.task_name,
    t.kind,
    t.category,
    t.station_ref,
    t.workstation,
    t.lot_ref,
    t.item_ref,
    t.buyer,
    t.application_ref,
    t.permit_ref,
    t.required_workers,
    t.start_minute,
    t.finish_minute,
    t.priority,
    COUNT(a.worker_name) AS staffing_count,
    CASE WHEN COUNT(a.worker_name) >= t.required_workers THEN 1 ELSE 0 END
        AS sufficiently_staffed,
    GROUP_CONCAT(a.worker_name, '、') AS assigned_worker_names
FROM loading_tasks AS t
LEFT JOIN loading_assignments AS a
    ON a.task_ref = t.ref
    AND a.day = t.day
    AND a.status = 'active'
    AND a.start_minute = t.start_minute
    AND a.finish_minute = t.finish_minute
GROUP BY t.ref;
