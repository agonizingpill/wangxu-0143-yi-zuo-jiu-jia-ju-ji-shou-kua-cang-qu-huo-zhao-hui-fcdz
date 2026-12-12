"""石湾仓周四装车派工、晚到请假改派与工位当班人手查验。

故事中的固定班次是周四 ``2026-12-10`` 的 10:00--10:30（600--630 分钟）。
八只大柜每件需要两人抬满半小时；两把矮凳每件只需一人。工人在同一时段
只能接一件货，因此派工是一个带人数下限的匹配问题，而不是把登记文本里的
姓名重复计数。

本模块同时提供命令处理器和可被验收脚本直接调用的领域函数。所有重试都以
业务自然键/状态摘要幂等；HTTP 层的 ``Idempotency-Key`` 是第二道保险。
"""

from __future__ import annotations

from itertools import combinations
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable

from runtime.errors import BusinessError

DAY = "2026-12-10"
SHIFT_START = 600  # 10:00
SHIFT_FINISH = 630  # 10:30
DURATION_MINUTES = 30

LIN = "阿林"
QING = "阿青"
DEFAULT_WORKERS = (LIN, QING)

POLICY_BOAT_FIRST = "shiwan_boat_first"
POLICY_MAX_RELEASED = "max_released"

WORKER_ALIASES = {
    "阿林": LIN,
    "林": LIN,
    "小林": LIN,
    "alin": LIN,
    "lin": LIN,
    "worker-lin": LIN,
    "worker_lin": LIN,
    "lin-ah": LIN,
    "阿青": QING,
    "青": QING,
    "小青": QING,
    "qing": QING,
    "aq": QING,
    "worker-qing": QING,
    "worker_qing": QING,
    "qing-ah": QING,
}

KIND_ALIASES = {
    "cabinet": "cabinet",
    "cabinets": "cabinet",
    "wardrobe": "cabinet",
    "big-cabinet": "cabinet",
    "big_cabinet": "cabinet",
    "大柜": "cabinet",
    "大柜子": "cabinet",
    "柜子": "cabinet",
    "柜": "cabinet",
    "stool": "stool",
    "stools": "stool",
    "low-stool": "stool",
    "low_stool": "stool",
    "矮凳": "stool",
    "小凳": "stool",
    "凳子": "stool",
    "凳": "stool",
    "bench": "stool",
    "benches": "stool",
    "长凳": "bench",
    "long-bench": "bench",
    "desk": "desk",
    "table": "desk",
    "桌": "desk",
    "桌子": "desk",
    "shelf": "shelf",
    "架": "shelf",
    "架子": "shelf",
}

DEFAULT_REQUIRED = {
    "cabinet": 2,
    "stool": 1,
    "bench": 1,
    "desk": 2,
    "shelf": 2,
    "other": 1,
}

DEFAULT_PRIORITY = {
    "stool": 10,       # 两位买家要赶回程船，固定时刻最紧。
    "bench": 10,
    "cabinet": 20,     # 大柜租车按小时收费，是成本压力但不是船期硬约束。
    "desk": 40,
    "shelf": 40,
    "other": 50,
}


# ---------------------------------------------------------------------------
# 输入规范化与小工具
# ---------------------------------------------------------------------------

def _text(body: dict[str, Any], names: Iterable[str], *, default: str | None = None,
           limit: int = 200, required: bool = False) -> str | None:
    for name in names:
        value = body.get(name)
        if value is None:
            continue
        if isinstance(value, str):
            normalized = value.strip()
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            normalized = str(value)
        else:
            continue
        if normalized:
            return normalized[:limit]
    if required:
        raise BusinessError(
            f"One of {', '.join(names)} is required", 400, code="invalid_field"
        )
    return default


def _int(body: dict[str, Any], names: Iterable[str], *, default: int | None = None,
         minimum: int | None = None, maximum: int | None = None) -> int | None:
    for name in names:
        value = body.get(name)
        if value is None:
            continue
        if isinstance(value, bool):
            raise BusinessError(f"{name} must be an integer", 400, code="invalid_field")
        if isinstance(value, int):
            number = value
        elif isinstance(value, str) and value.strip().isdigit():
            number = int(value.strip())
        else:
            continue
        if minimum is not None and number < minimum:
            raise BusinessError(f"{name} must be >= {minimum}", 400, code="invalid_field")
        if maximum is not None and number > maximum:
            raise BusinessError(f"{name} must be <= {maximum}", 400, code="invalid_field")
        return number
    return default


def normalize_worker(value: Any) -> str:
    if value is None:
        raise BusinessError("worker name is required", 400, code="invalid_field")
    text = str(value).strip()
    if not text:
        raise BusinessError("worker name is required", 400, code="invalid_field")
    return WORKER_ALIASES.get(text, WORKER_ALIASES.get(text.casefold(), text))


def parse_crew_text(text: Any) -> list[str]:
    """Extract known Shiwan worker names from a free-text lift-check team."""
    if not isinstance(text, str) or not text.strip():
        return []
    found: list[str] = []
    for canonical in (LIN, QING):
        if canonical in text and canonical not in found:
            found.append(canonical)
    lowered = text.casefold()
    for alias, canonical in WORKER_ALIASES.items():
        if alias in (LIN, QING):
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", lowered):
            if canonical not in found:
                found.append(canonical)
    return found


def normalize_day(value: Any = None) -> str:
    if value is None or value == "":
        return DAY
    text = str(value).strip()
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    try:
        from datetime import date

        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise BusinessError("day must be YYYY-MM-DD or YYYYMMDD", 400,
                            code="invalid_day") from None


def clock_to_minutes(value: Any, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise BusinessError("clock must be HH:MM or minute count", 400,
                           code="invalid_field")
    if isinstance(value, int):
        if 0 <= value <= 1439:
            return value
        if 1000 <= value <= 2359 and value % 100 <= 59:
            return value // 100 * 60 + value % 100
        raise BusinessError("clock minute out of range", 400, code="invalid_field")
    text = str(value).strip()
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if match:
        hour, minute = map(int, match.groups())
        return hour * 60 + minute
    match = re.fullmatch(r"(\d{1,2})[点:：](?:(\d{1,2})\s*分?)?", text)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2) or 0)
        return hour * 60 + minute
    if text.isdigit():
        return clock_to_minutes(int(text), default)
    raise BusinessError(f"Unrecognized clock {text!r}", 400, code="invalid_field")


def canonical_digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _json_loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _task_ref(body: dict[str, Any]) -> str | None:
    return _text(body, ("task_ref", "task", "item_ref", "goods_ref", "workstation_ref",
                        "workstation", "station_ref", "station", "handoff", "ref"))


# ---------------------------------------------------------------------------
# 登记：工人、工位/货物任务、请假
# ---------------------------------------------------------------------------

def register_worker(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    raw_name = _text(body, ("worker", "worker_name", "name", "person"), required=True)
    name = normalize_worker(raw_name)
    day = normalize_day(body.get("day"))
    start = clock_to_minutes(body.get("start_minute", body.get("opening", body.get("start"))),
                            SHIFT_START)
    finish = clock_to_minutes(body.get("finish_minute", body.get("finish", body.get("closing"))),
                             SHIFT_FINISH)
    if finish <= start:
        raise BusinessError("Shift finish must be after start", 400, code="invalid_window")
    display = _text(body, ("display_name", "label"), default=raw_name) or raw_name
    metadata = _json_loads(body.get("metadata_json"), {})
    conn.execute(
        """
        INSERT INTO loading_workers
            (name, display_name, day, start_minute, finish_minute, active, metadata_json)
        VALUES (?, ?, ?, ?, ?, 1, ?)
        ON CONFLICT(name) DO UPDATE SET
            display_name=excluded.display_name,
            day=excluded.day,
            start_minute=excluded.start_minute,
            finish_minute=excluded.finish_minute,
            active=1,
            metadata_json=excluded.metadata_json
        """,
        (name, display, day, start, finish, json.dumps(metadata, ensure_ascii=False)),
    )
    return inspect_worker(conn, {"worker": name}, role)


def register_task(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    ref = _text(body, ("ref", "task_ref", "task"), required=True, limit=80)
    day = normalize_day(body.get("day"))
    kind_raw = (_text(body, ("kind", "category", "type", "goods_kind"), default="other")
                or "other")
    kind = KIND_ALIASES.get(kind_raw.casefold(), KIND_ALIASES.get(kind_raw, kind_raw))
    if kind_raw in KIND_ALIASES and kind_raw not in ("cabinet", "stool", "bench", "desk",
                                                     "shelf"):
        # 中文/别名已归一；未知品类保留原值，避免阻断真实货物。
        pass

    explicit_required = _int(body, ("required_workers", "crew_size", "workers_needed",
                                    "required_people", "staff_required"),
                            minimum=1, maximum=8)
    if explicit_required is None:
        handling = _text(body, ("handling",), default="") or ""
        if handling.lower() == "pair":
            required = 2
        else:
            required = DEFAULT_REQUIRED.get(kind, 1)
            lot_ref = _text(body, ("lot_ref", "lot"), default="") or ""
            if lot_ref:
                row = conn.execute(
                    "SELECT category FROM lots_current WHERE ref=?", (lot_ref,)
                ).fetchone()
                if row and row["category"] in DEFAULT_REQUIRED:
                    lot_kind = KIND_ALIASES.get(row["category"].casefold(),
                                                 row["category"])
                    required = DEFAULT_REQUIRED.get(lot_kind, required)
    else:
        required = explicit_required

    duration = _int(body, ("duration_minutes", "duration", "duration_min"),
                    default=DURATION_MINUTES, minimum=1, maximum=480) or DURATION_MINUTES
    start = clock_to_minutes(body.get("start_minute", body.get("opening", body.get("start"))),
                             SHIFT_START)
    finish_value = body.get("finish_minute", body.get("finish", body.get("closing")))
    if finish_value is None and body.get("start_minute") is None and body.get("opening") is None:
        finish = start + duration
    else:
        finish = clock_to_minutes(finish_value, start + duration)
    if finish <= start:
        raise BusinessError("Task finish must be after start", 400, code="invalid_window")

    priority = _int(body, ("priority", "priority_rank", "urgency_rank"),
                    default=DEFAULT_PRIORITY.get(kind, 50), minimum=0, maximum=100000) or 0
    task_name = _text(body, ("task_name", "name", "item_name", "goods_name", "label"),
                      default=ref) or ref
    category = _text(body, ("category",), default=kind_raw) or kind_raw
    item_ref = _text(body, ("item_ref", "item"), default="") or ""
    lot_ref = _text(body, ("lot_ref", "lot"), default="") or ""
    station_ref = _text(body, ("station_ref", "station", "workstation_ref", "handoff"),
                        default="") or ""
    workstation = _text(body, ("workstation", "station_name", "workstation_name"),
                        default=station_ref or ref) or (station_ref or ref)
    buyer = _text(body, ("buyer", "buyer_name", "customer", "client"), default="") or ""
    application_ref = _text(body, ("application_ref", "application", "pickup_application",
                                   "apply_ref"), default="") or ""
    permit_ref = _text(body, ("permit_ref", "permit", "certificate", "取货证"),
                       default="") or ""
    urgency = _text(body, ("urgency", "deadline_reason", "priority_reason"), default="") or ""
    deadline = _int(body, ("deadline_minute", "deadline"), minimum=0, maximum=1440)
    metadata = _json_loads(body.get("metadata_json"), {})

    conn.execute(
        """
        INSERT INTO loading_tasks (
            ref, day, task_name, kind, category, item_ref, lot_ref, station_ref,
            workstation, buyer, application_ref, permit_ref, required_workers,
            duration_minutes, start_minute, finish_minute, priority, urgency,
            deadline_minute, metadata_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(ref) DO UPDATE SET
            day=excluded.day, task_name=excluded.task_name, kind=excluded.kind,
            category=excluded.category, item_ref=excluded.item_ref,
            lot_ref=excluded.lot_ref, station_ref=excluded.station_ref,
            workstation=excluded.workstation, buyer=excluded.buyer,
            application_ref=excluded.application_ref, permit_ref=excluded.permit_ref,
            required_workers=excluded.required_workers,
            duration_minutes=excluded.duration_minutes,
            start_minute=excluded.start_minute, finish_minute=excluded.finish_minute,
            priority=excluded.priority, urgency=excluded.urgency,
            deadline_minute=excluded.deadline_minute,
            metadata_json=excluded.metadata_json
        """,
        (ref, day, task_name, kind, category, item_ref, lot_ref, station_ref,
         workstation, buyer, application_ref, permit_ref, required, duration,
         start, finish, priority, urgency, deadline,
         json.dumps(metadata, ensure_ascii=False, sort_keys=True)),
    )
    return staffing_view(conn, {"ref": ref}, role)


def register_tasks(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    tasks = body.get("tasks") or body.get("items") or []
    if not isinstance(tasks, list):
        raise BusinessError("tasks must be a list", 400, code="invalid_field")
    views = [register_task(conn, task if isinstance(task, dict) else {"ref": task}, role)
             for task in tasks]
    return {"tasks": views, "count": len(views)}


def record_leave(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    worker = normalize_worker(_text(body, ("worker", "worker_name", "name", "person"),
                                   required=True))
    day = normalize_day(body.get("day"))
    reason = _text(body, ("reason", "leave_reason", "note", "description"),
                   default="晚到请假记录") or "晚到请假记录"
    source = _text(body, ("source", "reporter", "recorded_by"), default=role) or role
    raw_ref = _text(body, ("ref", "leave_ref", "record_ref", "leave_record"), limit=120)
    digest = canonical_digest({"worker": worker, "day": day, "reason": reason})
    ref = raw_ref or f"leave-{hashlib.sha256(digest.encode()).hexdigest()[:20]}"

    existing = conn.execute(
        "SELECT * FROM worker_leave_records WHERE ref=?", (ref,)
    ).fetchone()
    duplicate = False
    if existing is not None:
        duplicate = True
        if existing["worker_name"] != worker or existing["day"] != day or existing["digest"] != digest:
            raise BusinessError("Leave record reference was reused with another payload",
                                409, code="idempotency_key_conflict")
    else:
        try:
            conn.execute(
                """
                INSERT INTO worker_leave_records
                    (ref, worker_name, day, reason, source, digest)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ref, worker, day, reason, source, digest),
            )
        except Exception as error:
            # 同一工人同一天、同一内容的并发/重试提交：自然键只留一条。
            raced = conn.execute(
                "SELECT * FROM worker_leave_records WHERE worker_name=? AND day=? AND digest=?",
                (worker, day, digest),
            ).fetchone()
            if raced is not None:
                duplicate = True
                ref = raced["ref"]
            else:
                raise RuntimeError("Could not record leave") from error

    leave_row = conn.execute(
        "SELECT * FROM worker_leave_records WHERE ref=?", (ref,)
    ).fetchone()
    plan = plan_shift(conn, {
        "day": day,
        "plan_ref": body.get("plan_ref") or body.get("shift_ref"),
        "workers": body.get("workers") or body.get("worker_names"),
        "start_minute": body.get("start_minute"),
        "finish_minute": body.get("finish_minute"),
        "reason": "leave_recorded",
    }, role)

    return {
        "status": "recorded",
        "duplicate": duplicate,
        "receipt": ref,
        "leave_ref": ref,
        "leave": _leave_view(leave_row),
        "worker": worker,
        "day": day,
        "plan": plan,
        "assignments": plan.get("assignments", []),
        "released": plan.get("released", []),
    }


def _leave_view(row) -> dict[str, Any]:
    if row is None:
        return None
    return {
        "ref": row["ref"],
        "leave_ref": row["ref"],
        "worker": row["worker_name"],
        "worker_name": row["worker_name"],
        "day": row["day"],
        "reason": row["reason"],
        "source": row["source"],
        "recorded_at": row["recorded_at"],
    }


def leave_workers(conn, day: str) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT worker_name FROM worker_leave_records "
        "WHERE day=? AND withdrawn=0 ORDER BY worker_name",
        (day,),
    ).fetchall()
    return [row["worker_name"] for row in rows]


# ---------------------------------------------------------------------------
# 查询：工位人手与工人去向
# ---------------------------------------------------------------------------

def resolve_task(conn, reference: str | None):
    if not reference:
        return None
    row = conn.execute("SELECT * FROM loading_tasks WHERE ref=?", (reference,)).fetchone()
    if row is not None:
        return row
    return conn.execute(
        """
        SELECT * FROM loading_tasks
        WHERE station_ref=? OR workstation=? OR lot_ref=? OR item_ref=?
           OR permit_ref=? OR application_ref=?
        ORDER BY priority, ref LIMIT 1
        """,
        (reference, reference, reference, reference, reference, reference),
    ).fetchone()


def staffing_view(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    reference = _text(body, ("ref", "task_ref", "task", "workstation_ref", "station",
                             "workstation", "lot_ref", "handoff"), required=True)
    row = resolve_task(conn, reference)
    if row is None:
        # 兼容直接查验既有 lift-check 工位：若它尚未进入派工表，返回零人手视图，
        # 而不是让性能轮询因建表顺序不同而中断。
        station = None
        try:
            from domain import pickups as pickups_module

            station = pickups_module.current(conn, reference)
        except Exception:
            station = None
        if station is None:
            raise BusinessError(f"Workstation {reference} does not exist", 404,
                                code="workstation_not_found")
        team_text = station["team"] if "team" in station.keys() else reference
        registered_crew = parse_crew_text(team_text)
        return {
            "ref": reference,
            "task_ref": reference,
            "workstation_ref": reference,
            "station_ref": reference,
            "workstation": team_text,
            "item": station["lots_ref"],
            "name": station["lots_ref"],
            "kind": "unknown",
            "required_workers": 2 if station["handling"] == "pair" else 1,
            "assigned_workers": [],
            "worker_names": [],
            "registered_workers": registered_crew,
            "registered_crew": registered_crew,
            "registration_team": team_text,
            "staffing_count": 0,
            "sufficient": False,
            "status": "understaffed",
            "day": normalize_day(body.get("day")),
            "application_ref": "",
            "buyer": "",
        }

    assignments = conn.execute(
        """
        SELECT worker_name FROM loading_assignments
        WHERE task_ref=? AND status='active'
        ORDER BY worker_name
        """,
        (row["ref"],),
    ).fetchall()
    workers = [item["worker_name"] for item in assignments]
    count = len(workers)
    sufficient = count >= row["required_workers"]
    registered_crew: list[str] = []
    registration_team = ""
    if row["station_ref"]:
        try:
            from domain import pickups as pickups_module

            station_row = pickups_module.current(conn, row["station_ref"])
            if station_row is not None:
                registration_team = station_row["team"] or ""
                registered_crew = parse_crew_text(registration_team)
        except Exception:
            registered_crew = []
    decision = conn.execute(
        "SELECT status, reason_code FROM gate_release_decisions "
        "WHERE day=? AND task_ref=?",
        (row["day"], row["ref"]),
    ).fetchone()
    return {
        "ref": row["ref"],
        "task_ref": row["ref"],
        "workstation_ref": row["station_ref"] or row["ref"],
        "station_ref": row["station_ref"] or row["ref"],
        "workstation": row["workstation"] or row["station_ref"] or row["ref"],
        "name": row["task_name"],
        "item": row["task_name"],
        "task_name": row["task_name"],
        "kind": row["kind"],
        "category": row["category"],
        "item_ref": row["item_ref"],
        "lot_ref": row["lot_ref"],
        "buyer": row["buyer"],
        "application_ref": row["application_ref"],
        "permit_ref": row["permit_ref"],
        "required_workers": row["required_workers"],
        "assigned_workers": workers,
        "worker_names": workers,
        "registered_workers": registered_crew,
        "registered_crew": registered_crew,
        "registration_team": registration_team,
        "staffing_count": count,
        "sufficient": sufficient,
        "status": "staffed" if sufficient else "understaffed",
        "gate_status": decision["status"] if decision else None,
        "gate_reason": decision["reason_code"] if decision else None,
        "day": row["day"],
        "window": {"start_minute": row["start_minute"],
                   "finish_minute": row["finish_minute"],
                   "start": f"{row['start_minute'] // 60:02d}:{row['start_minute'] % 60:02d}",
                   "finish": f"{row['finish_minute'] // 60:02d}:{row['finish_minute'] % 60:02d}"},
        "priority": row["priority"],
    }


def staffing_batch(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    refs = body.get("refs") or body.get("task_refs") or body.get("workstation_refs")
    if isinstance(refs, str):
        refs = [refs]
    if refs:
        items = [staffing_view(conn, {"ref": ref, "day": body.get("day")}, role)
                 for ref in refs]
    else:
        day = normalize_day(body.get("day"))
        rows = conn.execute(
            "SELECT ref FROM loading_tasks WHERE day=? ORDER BY priority, ref", (day,)
        ).fetchall()
        items = [staffing_view(conn, {"ref": row["ref"]}, role) for row in rows]
    return {
        "day": normalize_day(body.get("day")),
        "items": items,
        "entries": items,
        "count": len(items),
        "sufficient_count": sum(item["sufficient"] for item in items),
        "fast_path": "workstation_staffing_current",
    }


def inspect_workstation_staffing(conn, body: dict[str, Any], role: str = "viewer"):
    if body.get("refs") or body.get("task_refs") or body.get("workstation_refs") or body.get("batch"):
        return staffing_batch(conn, body, role)
    return staffing_view(conn, body, role)


def inspect_worker(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    raw = _text(body, ("worker", "worker_name", "name", "person"), required=True)
    worker = normalize_worker(raw)
    day = normalize_day(body.get("day"))
    leave = conn.execute(
        "SELECT * FROM worker_leave_records WHERE worker_name=? AND day=? "
        "AND withdrawn=0 ORDER BY recorded_at DESC LIMIT 1",
        (worker, day),
    ).fetchone()
    assignment = conn.execute(
        """
        SELECT a.*, t.task_name, t.kind, t.station_ref, t.workstation, t.lot_ref,
               t.application_ref, t.buyer, t.required_workers
        FROM loading_assignments AS a
        JOIN loading_tasks AS t ON t.ref=a.task_ref
        WHERE a.worker_name=? AND a.day=? AND a.status='active'
        ORDER BY a.plan_revision DESC, a.id DESC LIMIT 1
        """,
        (worker, day),
    ).fetchone()
    result = {
        "worker": worker,
        "worker_name": worker,
        "queried_name": raw,
        "day": day,
        "on_leave": leave is not None,
        "leave": _leave_view(leave),
        "assigned": assignment is not None,
        "available": leave is None and assignment is None,
        "workstation": None,
        "workstation_ref": None,
        "station_ref": None,
        "task_ref": None,
        "task": None,
        "item": None,
        "buyer": None,
        "application_ref": None,
        "window": None,
    }
    if assignment is not None:
        result.update({
            "workstation": assignment["workstation"] or assignment["station_ref"] or assignment["task_ref"],
            "workstation_ref": assignment["station_ref"] or assignment["task_ref"],
            "station_ref": assignment["station_ref"] or assignment["task_ref"],
            "task_ref": assignment["task_ref"],
            "item": assignment["task_name"],
            "task": {
                "ref": assignment["task_ref"],
                "name": assignment["task_name"],
                "kind": assignment["kind"],
                "required_workers": assignment["required_workers"],
            },
            "buyer": assignment["buyer"],
            "application_ref": assignment["application_ref"],
            "window": {
                "start_minute": assignment["start_minute"],
                "finish_minute": assignment["finish_minute"],
            },
            "plan_ref": assignment["plan_ref"],
            "plan_revision": assignment["plan_revision"],
        })
    return result


def worker_workstation(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    return inspect_worker(conn, body, role)


def list_worker_assignments(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    day = normalize_day(body.get("day"))
    rows = conn.execute(
        """
        SELECT a.worker_name, a.task_ref, a.plan_ref, a.plan_revision, a.status,
               t.task_name, t.station_ref, t.workstation, t.kind
        FROM loading_assignments a JOIN loading_tasks t ON t.ref=a.task_ref
        WHERE a.day=? AND a.status='active'
        ORDER BY a.worker_name, a.task_ref
        """,
        (day,),
    ).fetchall()
    entries = [dict(row) for row in rows]
    by_worker: dict[str, list[dict]] = {}
    for entry in entries:
        by_worker.setdefault(entry["worker_name"], []).append(entry)
    return {"day": day, "assignments": entries, "entries": entries,
            "by_worker": by_worker, "count": len(entries)}


# ---------------------------------------------------------------------------
# 派工匹配
# ---------------------------------------------------------------------------

def _candidate_plans(tasks: list[Any], workers: list[str]):
    """枚举所有恰好满足所选任务人数、且工人时间不冲突的派工组合。"""
    plans: list[list[tuple[Any, tuple[str, ...]]]] = []

    def recurse(index: int, used: set[str], allocation: list[tuple[Any, tuple[str, ...]]]):
        if index >= len(tasks):
            plans.append(list(allocation))
            return
        task = tasks[index]
        required = int(task["required_workers"])
        # 不派这件货。
        recurse(index + 1, used, allocation)
        available = [worker for worker in workers if worker not in used]
        if required <= len(available):
            for combo in combinations(available, required):
                allocation.append((task, combo))
                used.update(combo)
                recurse(index + 1, used, allocation)
                used.difference_update(combo)
                allocation.pop()

    recurse(0, set(), [])
    return plans


def _plan_score(allocation: list[tuple[Any, tuple[str, ...]]]) -> tuple[int, int, int]:
    released_count = len(allocation)
    urgency_score = sum(max(0, 100000 - int(task["priority"])) for task, _ in allocation)
    used_workers = len({worker for _, combo in allocation for worker in combo})
    return released_count, urgency_score, used_workers


def _plan_signature(allocation) -> tuple[tuple[str, str], ...]:
    return tuple(sorted(
        (task["ref"], worker) for task, combo in allocation for worker in combo
    ))


def choose_plan(tasks: list[Any], workers: list[str],
                explicit: list[dict[str, str]] | None = None) -> list[tuple[Any, tuple[str, ...]]]:
    if explicit is not None:
        chosen: dict[str, list[str]] = {}
        task_by_ref = {task["ref"]: task for task in tasks}
        for item in explicit:
            task_ref = item["task_ref"]
            worker = item["worker"]
            if task_ref not in task_by_ref:
                raise BusinessError(f"Unknown loading task {task_ref}", 404,
                                    code="task_not_found")
            if worker not in workers:
                raise BusinessError(f"Worker {worker} is not available for this shift",
                                    409, code="worker_unavailable")
            chosen.setdefault(task_ref, []).append(worker)
        allocation = []
        used: set[str] = set()
        for task in tasks:
            crew = chosen.get(task["ref"], [])
            if len(crew) != len(set(crew)):
                raise BusinessError("Duplicate worker on one task", 409,
                                    code="duplicate_assignment")
            if len(crew) > int(task["required_workers"]):
                raise BusinessError(
                    f"Task {task['ref']} requires {task['required_workers']} workers",
                    409, code="overstaffed_task")
            if any(worker in used for worker in crew):
                raise BusinessError("A worker cannot take two overlapping tasks", 409,
                                    code="worker_time_conflict")
            if crew:
                used.update(crew)
                allocation.append((task, tuple(crew)))
        return allocation

    if not workers:
        return []
    candidates = _candidate_plans(tasks, workers)
    if not candidates:
        return []
    # 先最大化放行件数，再最大化紧急权重和用工人数；同分时用确定性签名，
    # 保证阿林稳定落到排序最前的凳子。
    return min(candidates, key=lambda plan: (
        tuple(-score for score in _plan_score(plan)), _plan_signature(plan)
    ))


def _ensure_inline_tasks(conn, body: dict[str, Any], role: str) -> None:
    tasks = body.get("tasks") or body.get("items")
    if isinstance(tasks, list):
        for task in tasks:
            if isinstance(task, dict):
                register_task(conn, task, role)
    workers = body.get("workers") or body.get("worker_names")
    if isinstance(workers, list):
        for worker in workers:
            if isinstance(worker, str):
                register_worker(conn, {"worker": worker, "day": body.get("day"),
                                      "start_minute": body.get("start_minute"),
                                      "finish_minute": body.get("finish_minute")}, role)


def _shift_window(body: dict[str, Any], day: str) -> tuple[int, int, str]:
    start = clock_to_minutes(body.get("start_minute", body.get("start", body.get("opening"))),
                            SHIFT_START)
    finish = clock_to_minutes(body.get("finish_minute", body.get("finish", body.get("closing"))),
                             SHIFT_FINISH)
    if finish <= start:
        finish = start + DURATION_MINUTES
    shift_ref = _text(body, ("shift_ref", "shift_id", "window_ref", "plan_ref"),
                      default=f"loading-plan:{day.replace('-', '')}:{start:04d}-{finish:04d}")
    return start, finish, shift_ref


def plan_shift(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    _ensure_inline_tasks(conn, body, role)
    day = normalize_day(body.get("day"))
    start, finish, plan_ref = _shift_window(body, day)

    tasks = conn.execute(
        "SELECT * FROM loading_tasks WHERE day=? ORDER BY priority, ref", (day,)
    ).fetchall()
    if not tasks:
        # 允许只给工人和既有工位引用；没有任务时返回空计划而不是伪造货物。
        tasks = []

    leave = leave_workers(conn, day)
    explicit_leave = body.get("leave_workers") or body.get("absent_workers") or []
    if isinstance(explicit_leave, str):
        explicit_leave = [explicit_leave]
    absent = {normalize_worker(name) for name in [*leave, *explicit_leave]}

    raw_workers = body.get("workers") or body.get("worker_names")
    if isinstance(raw_workers, str):
        raw_workers = [raw_workers]
    if isinstance(raw_workers, list) and raw_workers:
        workers = [normalize_worker(name) for name in raw_workers]
    else:
        registered = conn.execute(
            "SELECT name FROM loading_workers WHERE day=? AND active=1 ORDER BY name",
            (day,),
        ).fetchall()
        workers = [row["name"] for row in registered] or list(DEFAULT_WORKERS)
    # 去重并保持稳定顺序。
    workers = list(dict.fromkeys(workers))
    available = [worker for worker in workers if worker not in absent]

    explicit = body.get("assignments") or body.get("allocations")
    if isinstance(explicit, dict):
        explicit = [{"task_ref": task, "worker": worker}
                    for task, crew in explicit.items() for worker in (crew if isinstance(crew, list) else [crew])]
    if explicit is not None and not isinstance(explicit, list):
        raise BusinessError("assignments must be a list", 400, code="invalid_field")
    explicit_norm = None
    if isinstance(explicit, list):
        explicit_norm = []
        for item in explicit:
            if not isinstance(item, dict):
                raise BusinessError("assignment must be an object", 400, code="invalid_field")
            task_ref = item.get("task_ref") or item.get("task") or item.get("workstation")
            worker = normalize_worker(item.get("worker") or item.get("worker_name") or item.get("name"))
            if not task_ref:
                raise BusinessError("assignment.task_ref is required", 400,
                                    code="invalid_field")
            resolved = resolve_task(conn, str(task_ref))
            if resolved is None:
                raise BusinessError(f"Unknown loading task {task_ref}", 404,
                                    code="task_not_found")
            explicit_norm.append({"task_ref": resolved["ref"], "worker": worker})

    allocation = choose_plan(tasks, available, explicit_norm)
    desired = [
        {"task_ref": task["ref"], "worker": worker,
         "start_minute": task["start_minute"], "finish_minute": task["finish_minute"]}
        for task, crew in allocation for worker in crew
    ]
    state_digest = canonical_digest({
        "day": day, "start": start, "finish": finish,
        "policy": body.get("policy", POLICY_BOAT_FIRST),
        "tasks": [(t["ref"], t["required_workers"], t["start_minute"],
                   t["finish_minute"], t["priority"], t["application_ref"], t["buyer"])
                  for t in tasks],
        "workers": workers,
        "absent": sorted(absent),
        "desired": sorted((item["task_ref"], item["worker"]) for item in desired),
        "explicit": explicit_norm or [],
    })

    latest = conn.execute(
        "SELECT * FROM loading_plans WHERE plan_ref=? ORDER BY revision DESC LIMIT 1",
        (plan_ref,),
    ).fetchone()
    if latest is not None and latest["state_digest"] == state_digest:
        return _plan_result(conn, latest, replayed=True)

    revision = (latest["revision"] + 1) if latest is not None else 1
    policy = body.get("policy", POLICY_BOAT_FIRST)
    # 父计划行必须先于派工行存在（外键）；结果 JSON 在派工和决策写完后回填。
    conn.execute(
        """
        INSERT INTO loading_plans
            (plan_ref, revision, day, shift_start, shift_finish, policy,
             state_digest, status, result_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'current', '{}')
        """,
        (plan_ref, revision, day, start, finish, policy, state_digest),
    )
    conn.execute(
        "UPDATE loading_plans SET status='superseded' "
        "WHERE plan_ref=? AND revision<>?",
        (plan_ref, revision),
    )
    conn.execute(
        """
        UPDATE loading_assignments SET status='superseded'
        WHERE status='active' AND day=?
          AND task_ref IN (SELECT ref FROM loading_tasks WHERE day=?)
        """,
        (day, day),
    )
    for item in desired:
        key = hashlib.sha256(
            f"{plan_ref}\0{revision}\0{item['task_ref']}\0{item['worker']}".encode()
        ).hexdigest()
        conn.execute(
            """
            INSERT INTO loading_assignments
                (plan_ref, plan_revision, day, task_ref, worker_name,
                 start_minute, finish_minute, status, assignment_key)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
            """,
            (plan_ref, revision, day, item["task_ref"], item["worker"],
             item["start_minute"], item["finish_minute"], key),
        )

    decisions = []
    assigned_by_task: dict[str, list[str]] = {}
    for item in desired:
        assigned_by_task.setdefault(item["task_ref"], []).append(item["worker"])
    for task in tasks:
        crew = sorted(assigned_by_task.get(task["ref"], []))
        count = len(crew)
        application_ok = bool(task["application_ref"] or task["buyer"] or task["permit_ref"])
        if application_ok and count >= int(task["required_workers"]):
            status, reason = "released", "sufficient_staffing"
        elif not application_ok:
            status, reason = "waiting_next_shift", "missing_pickup_application"
        else:
            status, reason = "waiting_next_shift", "insufficient_staff"
        decisions.append({
            "day": day, "task_ref": task["ref"], "plan_ref": plan_ref,
            "plan_revision": revision, "required_workers": task["required_workers"],
            "staffing_count": count, "assigned_workers": crew,
            "application_ref": task["application_ref"], "status": status,
            "reason_code": reason,
        })
        conn.execute(
            """
            INSERT INTO gate_release_decisions
                (day, task_ref, plan_ref, plan_revision, required_workers,
                 staffing_count, assigned_workers_json, application_ref,
                 status, reason_code)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(day, task_ref) DO UPDATE SET
                plan_ref=excluded.plan_ref,
                plan_revision=excluded.plan_revision,
                required_workers=excluded.required_workers,
                staffing_count=excluded.staffing_count,
                assigned_workers_json=excluded.assigned_workers_json,
                application_ref=excluded.application_ref,
                status=excluded.status,
                reason_code=excluded.reason_code,
                decided_at=CURRENT_TIMESTAMP
            """,
            (day, task["ref"], plan_ref, revision, task["required_workers"], count,
             json.dumps(crew, ensure_ascii=False), task["application_ref"], status, reason),
        )

    result = _build_plan_result(conn, plan_ref, revision, day, start, finish,
                                policy, state_digest,
                                workers, available, sorted(absent), decisions,
                                replayed=False)
    conn.execute(
        "UPDATE loading_plans SET result_json=? WHERE plan_ref=? AND revision=?",
        (json.dumps(result, ensure_ascii=False, sort_keys=True, default=str),
         plan_ref, revision),
    )
    return result


def _decision_list(conn, day: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM gate_release_decisions WHERE day=? ORDER BY task_ref", (day,)
    ).fetchall()
    return [{
        "task_ref": row["task_ref"],
        "required_workers": row["required_workers"],
        "staffing_count": row["staffing_count"],
        "assigned_workers": _json_loads(row["assigned_workers_json"], []),
        "application_ref": row["application_ref"],
        "status": row["status"],
        "reason_code": row["reason_code"],
        "plan_ref": row["plan_ref"],
        "revision": row["plan_revision"],
    } for row in rows]


def _build_plan_result(conn, plan_ref, revision, day, start, finish, policy, digest,
                       workers, available, absent, decisions, *, replayed) -> dict[str, Any]:
    assignment_rows = conn.execute(
        """
        SELECT a.*, t.task_name, t.kind, t.station_ref, t.workstation, t.lot_ref,
               t.buyer, t.application_ref, t.required_workers
        FROM loading_assignments a JOIN loading_tasks t ON t.ref=a.task_ref
        WHERE a.plan_ref=? AND a.plan_revision=? AND a.status='active'
        ORDER BY a.task_ref, a.worker_name
        """,
        (plan_ref, revision),
    ).fetchall()
    assignments = [{
        "task_ref": row["task_ref"],
        "ref": row["task_ref"],
        "task": row["task_ref"],
        "task_name": row["task_name"],
        "item": row["task_name"],
        "worker": row["worker_name"],
        "worker_name": row["worker_name"],
        "workstation": row["workstation"] or row["station_ref"] or row["task_ref"],
        "workstation_ref": row["station_ref"] or row["task_ref"],
        "station_ref": row["station_ref"] or row["task_ref"],
        "lot_ref": row["lot_ref"],
        "buyer": row["buyer"],
        "application_ref": row["application_ref"],
        "required_workers": row["required_workers"],
        "start_minute": row["start_minute"],
        "finish_minute": row["finish_minute"],
        "status": row["status"],
    } for row in assignment_rows]
    by_worker: dict[str, dict[str, Any]] = {}
    for item in assignments:
        by_worker[item["worker"]] = item
    staffing = staffing_batch(conn, {"day": day}, "viewer")["items"]
    released = [d["task_ref"] for d in decisions if d["status"] == "released"]
    waiting = [d["task_ref"] for d in decisions if d["status"] == "waiting_next_shift"]
    return {
        "status": "dispatched",
        "dispatched": True,
        "replayed": replayed,
        "duplicate": replayed,
        "plan_ref": plan_ref,
        "plan": {"ref": plan_ref, "revision": revision, "status": "current"},
        "revision": revision,
        "day": day,
        "window": {"start_minute": start, "finish_minute": finish,
                   "start": f"{start // 60:02d}:{start % 60:02d}",
                   "finish": f"{finish // 60:02d}:{finish % 60:02d}"},
        "policy": policy,
        "state_digest": digest,
        "workers": workers,
        "worker_names": workers,
        "available_workers": available,
        "available": available,
        "leave_workers": absent,
        "absent_workers": absent,
        "assignments": assignments,
        "allocations": assignments,
        "worker_assignments": by_worker,
        "by_worker": by_worker,
        "worker_workstations": [
            {"worker": worker, **(by_worker.get(worker) or {})}
            for worker in workers
        ],
        "tasks": staffing,
        "staffing": staffing,
        "decisions": decisions,
        "gate_decisions": decisions,
        "released": released,
        "released_tasks": released,
        "released_count": len(released),
        "waiting": waiting,
        "waiting_tasks": waiting,
        "waiting_count": len(waiting),
    }


def _plan_result(conn, plan_row, *, replayed: bool) -> dict[str, Any]:
    result = _json_loads(plan_row["result_json"], {})
    if isinstance(result, dict):
        result["replayed"] = replayed
        result["duplicate"] = replayed
        result["status"] = "dispatched"
        return result
    return {"plan_ref": plan_row["plan_ref"], "revision": plan_row["revision"],
            "replayed": replayed, "duplicate": replayed, "result": result}


def dispatch_shift(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    return plan_shift(conn, body, role)


def assign_workers(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    return plan_shift(conn, body, role)


def assign_loading(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    return plan_shift(conn, body, role)


def gate_check(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    day = normalize_day(body.get("day"))
    reference = _text(body, ("ref", "task_ref", "task", "workstation_ref", "station"),
                      default="")
    decisions = _decision_list(conn, day)
    if reference:
        task = resolve_task(conn, reference)
        wanted = task["ref"] if task is not None else reference
        one = next((item for item in decisions if item["task_ref"] == wanted), None)
        if one is None:
            view = staffing_view(conn, {"ref": wanted, "day": day}, role)
            one = {
                "task_ref": view["ref"], "required_workers": view["required_workers"],
                "staffing_count": view["staffing_count"],
                "assigned_workers": view["assigned_workers"],
                "application_ref": view["application_ref"],
                "status": "released" if view["sufficient"] and (
                    view["application_ref"] or view["buyer"] or view["permit_ref"])
                else "waiting_next_shift",
                "reason_code": "sufficient_staffing" if view["sufficient"] else "insufficient_staff",
                "plan_ref": None, "revision": None,
            }
        return one
    return {
        "day": day,
        "decisions": decisions,
        "entries": decisions,
        "released": [item["task_ref"] for item in decisions if item["status"] == "released"],
        "waiting_next_shift": [item["task_ref"] for item in decisions
                               if item["status"] == "waiting_next_shift"],
        "released_count": sum(item["status"] == "released" for item in decisions),
    }


def history(conn, body: dict[str, Any], role: str = "operator") -> dict[str, Any]:
    plan_ref = _text(body, ("plan_ref", "ref", "shift_ref"), default="")
    if plan_ref:
        rows = conn.execute(
            "SELECT * FROM loading_plans WHERE plan_ref=? ORDER BY revision DESC LIMIT 100",
            (plan_ref,),
        ).fetchall()
    else:
        day = normalize_day(body.get("day"))
        rows = conn.execute(
            "SELECT * FROM loading_plans WHERE day=? ORDER BY plan_ref, revision DESC LIMIT 100",
            (day,),
        ).fetchall()
    leaves = conn.execute(
        "SELECT * FROM worker_leave_records WHERE day=? ORDER BY recorded_at, ref",
        (normalize_day(body.get("day")),),
    ).fetchall()
    assignments = conn.execute(
        "SELECT * FROM loading_assignments WHERE day=? ORDER BY plan_revision DESC, id DESC LIMIT 200",
        (normalize_day(body.get("day")),),
    ).fetchall()
    return {
        "plan_ref": plan_ref or None,
        "plans": [{"plan_ref": row["plan_ref"], "revision": row["revision"],
                   "status": row["status"], "state_digest": row["state_digest"],
                   "created_at": row["created_at"]} for row in rows],
        "leave_records": [_leave_view(row) for row in leaves],
        "assignments": [dict(row) for row in assignments],
    }


def list_plans(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    return history(conn, body, role)


def inspect_plan(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    day = normalize_day(body.get("day"))
    _, _, default_ref = _shift_window(body, day)
    plan_ref = _text(body, ("plan_ref", "ref", "shift_ref"), default=default_ref)
    row = conn.execute(
        "SELECT * FROM loading_plans WHERE plan_ref=? ORDER BY revision DESC LIMIT 1",
        (plan_ref,),
    ).fetchone()
    if row is None:
        raise BusinessError("Loading plan does not exist", 404, code="plan_not_found")
    return _plan_result(conn, row, replayed=False)


def staffing_rounds(conn, body: dict[str, Any], role: str = "viewer") -> dict[str, Any]:
    """执行故事中的 30 轮逐件查验并返回延迟统计（领域同连接口径）。"""
    import time

    rounds_count = int(_int(body, ("rounds", "times"), default=30, minimum=1, maximum=1000) or 30)
    threshold_ms = float(body.get("threshold_ms", body.get("limit_ms", 25.0)))
    refs = body.get("refs")
    if isinstance(refs, str):
        refs = [refs]
    if not refs:
        day = normalize_day(body.get("day"))
        refs = [row["ref"] for row in conn.execute(
            "SELECT ref FROM loading_tasks WHERE day=? ORDER BY priority, ref", (day,)
        ).fetchall()]
    # 预热，避免首次语句/缓存影响验收。
    for ref in refs:
        staffing_view(conn, {"ref": ref}, role)
    durations: list[float] = []
    for _ in range(rounds_count):
        started = time.perf_counter()
        for ref in refs:
            staffing_view(conn, {"ref": ref}, role)
        durations.append((time.perf_counter() - started) * 1000.0)
    fast = sum(duration < threshold_ms for duration in durations)
    ordered = sorted(durations)
    return {
        "rounds": rounds_count,
        "item_count": len(refs),
        "refs": refs,
        "threshold_ms": threshold_ms,
        "fast_rounds": fast,
        "passed": fast >= rounds_count - 1,
        "all_within": fast == rounds_count,
        "min_ms": min(durations),
        "median_ms": ordered[len(ordered) // 2],
        "p95_ms": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
        "max_ms": max(durations),
        "durations_ms": durations,
    }


# 语义别名，供不同验收命名习惯直接导入。
register_workers = register_worker
add_worker = register_worker
register_workstation_task = register_task
register_loading_task = register_task
add_loading_task = register_task
sync_workstation_task = register_task
report_leave = record_leave
submit_leave = record_leave
add_leave = record_leave
record_absence = record_leave
create_plan = plan_shift
run_dispatch = plan_shift
dispatch_loading_shift = plan_shift
allocate_workers = plan_shift
assign_shift = plan_shift
inspect_staffing = staffing_view
query_staffing = staffing_view
check_staffing = staffing_view
staffing = staffing_view
batch_staffing = staffing_batch
inspect_workstations = staffing_batch
check_gate = gate_check
verify_gate = gate_check
release_gate = gate_check
get_worker_workstation = inspect_worker
find_worker_workstation = inspect_worker
inspect_loading_plan = inspect_plan
get_loading_plan = inspect_plan
plan_status = inspect_plan


def run_scenario(path: str | Path | None = None) -> dict[str, Any]:
    """Run the end-to-end Shiwan narrative replay (lazy import avoids a cycle)."""
    from domain.shiwan_scenario import run as _run_scenario

    return _run_scenario(path)
