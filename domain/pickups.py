"""装运工位签收配置 · 移坐 · 旧家具寄售跨仓取货召回。"""

from domain.contract import require_text, require_int
from domain import lots as lots_module
from domain import calendar_slots as calendar_slots_module
from domain import loading_dispatch as loading_module
from runtime.errors import BusinessError


def derive(conn, team, safe_cm, max_weight_kg, lots, calendar_slots):
    if len(team)<3:
        raise BusinessError('Pickup team must be identified',code='domain_rejection')
    return {'handling':'pair' if max_weight_kg>=40 else 'single','in_door':int(safe_cm>=lots['transfer_width'])}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM pickups_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    lots = lots_module.read_live(conn, row["lots_ref"])
    if lots is None or lots["revision"] != row["lots_revision"]:
        return None
    calendar_slots = calendar_slots_module.read_live(conn, row["calendar_slots_ref"])
    if calendar_slots is None or calendar_slots["revision"] != row["calendar_slots_revision"]:
        return None
    return dict(row)


def apply(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 0, 1000000000, default=0)
    source = require_text(body, "source", limit=80, default=role)
    old = current(conn, reference)
    observed = old["revision"] if old else 0
    if expect != observed:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old and old["withdrawn"]:
        raise BusinessError("Withdrawn references are closed", code="withdrawn")
    team = require_text(body, 'team')
    safe_cm = require_int(body, 'safe_cm', 1, 600)
    max_weight_kg = require_int(body, 'max_weight_kg', 1, 300)
    lots = lots_module.read_live(conn, require_text(body, 'lots', limit=80))
    if lots is None:
        raise BusinessError("Unavailable lots reference", code="stale_reference")
    calendar_slots = calendar_slots_module.read_live(conn, require_text(body, 'calendar_slots', limit=80))
    if calendar_slots is None:
        raise BusinessError("Unavailable calendar_slots reference", code="stale_reference")
    outcome = derive(conn, team, safe_cm, max_weight_kg, lots, calendar_slots)
    record = {
        'team': team,
        'safe_cm': safe_cm,
        'max_weight_kg': max_weight_kg,
        'lots_ref': lots["ref"],
        'lots_revision': lots["revision"],
        'calendar_slots_ref': calendar_slots["ref"],
        'calendar_slots_revision': calendar_slots["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO pickups_revisions (ref, revision, withdrawn, source, prior, team, safe_cm, max_weight_kg, handling, in_door, lots_ref, lots_revision, calendar_slots_ref, calendar_slots_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'team',
            'safe_cm',
            'max_weight_kg',
            'handling',
            'in_door',
            'lots_ref',
            'lots_revision',
            'calendar_slots_ref',
            'calendar_slots_revision',
        ))),
    )


def inspect(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    row = current(conn, reference)
    if row is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    active = read_live(conn, reference)
    if active is None and role == "viewer":
        return {"ref": reference, "revision": row["revision"], "status": "unavailable"}
    result = {**dict(row), "status": "current" if active is not None else "unavailable"}
    if active is None:
        return result
    # 石湾装车班的结构化当班人手：旧的 team 文本仍保留，新派工表给出可校验人数。
    try:
        staffing = loading_module.staffing_view(conn, {"ref": reference}, role)
        result["staffing"] = {
            "task_ref": staffing["task_ref"],
            "required_workers": staffing["required_workers"],
            "staffing_count": staffing["staffing_count"],
            "assigned_workers": staffing["assigned_workers"],
            "sufficient": staffing["sufficient"],
            "status": staffing["status"],
            "gate_status": staffing.get("gate_status"),
        }
        result["assigned_workers"] = staffing["assigned_workers"]
        result["staffing_count"] = staffing["staffing_count"]
        result["required_workers"] = staffing["required_workers"]
        result["sufficient_staffing"] = staffing["sufficient"]
    except BusinessError as error:
        if error.code != "workstation_not_found":
            raise
    return result


def history(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    prior_to = require_int(body, "before_revision", 1, 1000000001, default=1000000001)
    maximum = require_int(body, "limit", 1, 100, default=25)
    rows = conn.execute(
        "SELECT * FROM pickups_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
        (reference, prior_to, maximum),
    ).fetchall()
    if not rows and current(conn, reference) is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    return {"ref": reference, "revisions": [dict(row) for row in rows]}


def withdraw(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    expect = require_int(body, "expected_revision", 1, 1000000000)
    reason = require_text(body, "reason", limit=80)
    old = current(conn, reference)
    if old is None:
        raise BusinessError("Reference does not exist", 404, code="not_found")
    if old["revision"] != expect:
        raise BusinessError("Revision changed since last inspection", code="stale_revision")
    if old["withdrawn"]:
        return {"ref": reference, "revision": expect, "status": "withdrawn"}
    save(conn, reference, expect + 1, 1, reason, expect, old)
    return {"ref": reference, "revision": expect + 1, "status": "withdrawn"}


def available(conn, body, role):
    cursor = require_text(body, "after", limit=80, default="", allow_empty=True)
    maximum = require_int(body, "limit", 1, 100, default=25)
    candidates = conn.execute(
        "SELECT ref FROM pickups_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
        (cursor,),
    )
    entries = []
    for candidate in candidates:
        row = read_live(conn, candidate["ref"])
        if row is not None:
            entries.append(row)
            if len(entries) >= maximum:
                break
    return {"entries": entries, "after": entries[-1]["ref"] if len(entries) == maximum else None}


# 石湾装车派工能力也可经既有装运工位模块调用，便于验收接口沿用 inspect-lift-check。
def inspect_workstation_staffing(conn, body, role="viewer"):
    return loading_module.inspect_workstation_staffing(conn, body, role)


def staffing_view(conn, body, role="viewer"):
    return loading_module.staffing_view(conn, body, role)


def assign_loading_shift(conn, body, role="operator"):
    return loading_module.plan_shift(conn, body, role)


def record_worker_leave(conn, body, role="operator"):
    return loading_module.record_leave(conn, body, role)


def worker_workstation(conn, body, role="viewer"):
    return loading_module.inspect_worker(conn, body, role)
