"""重放“石湾仓周四装车”整段叙述，并输出可核验的检查报告。

用法：

    python3 -m app loading-scenario
    python3 scripts/run_loading_scenario.py
"""

from __future__ import annotations

import json
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from domain import loading_dispatch as loading
from domain import lots, pickups
from domain.seed import seed
from runtime import dispatch, storage

DAY = loading.DAY
LIN = loading.LIN
QING = loading.QING

CABINET_COUNT = 8
STOOL_COUNT = 2

CABINET_TASK = "shiwan-task-cabinet-{i:02d}"
CABINET_LOT = "shiwan-cabinet-{i:02d}"
CABINET_STATION = "shiwan-lift-cabinet-{i:02d}"
STOOL_TASK = "shiwan-task-stool-{i:02d}"
STOOL_LOT = "shiwan-stool-{i:02d}"
STOOL_STATION = "shiwan-lift-stool-{i:02d}"
QING_LEAVE_REF = "leave-qing-20261210"


def cabinet_task_ref(i: int) -> str:
    return CABINET_TASK.format(i=i)


def stool_task_ref(i: int) -> str:
    return STOOL_TASK.format(i=i)


def all_task_refs() -> list[str]:
    return [cabinet_task_ref(i) for i in range(1, CABINET_COUNT + 1)] + [
        stool_task_ref(i) for i in range(1, STOOL_COUNT + 1)
    ]


def build_scenario(conn) -> dict[str, Any]:
    """安装基础夹具和十件货：8 只大柜 + 2 把矮凳。"""
    seed(conn)

    loading.register_worker(conn, {
        "worker": LIN, "day": DAY, "start_minute": loading.SHIFT_START,
        "finish_minute": loading.SHIFT_FINISH, "display_name": "阿林",
    }, "operator")
    loading.register_worker(conn, {
        "worker": QING, "day": DAY, "start_minute": loading.SHIFT_START,
        "finish_minute": loading.SHIFT_FINISH, "display_name": "阿青",
    }, "operator")

    for i in range(1, CABINET_COUNT + 1):
        lot_ref = CABINET_LOT.format(i=i)
        station_ref = CABINET_STATION.format(i=i)
        if lots.current(conn, lot_ref) is None:
            lots.apply(conn, {
                "ref": lot_ref,
                "category": "cabinet",
                "material": "oak",
                "length_cm": 120,
                "depth_cm": 45,
                "ask": 130,
                "agreements": "permit-oak",
            }, "operator")
        if pickups.current(conn, station_ref) is None:
            pickups.apply(conn, {
                "ref": station_ref,
                "team": "阿林、阿青",
                "safe_cm": 95,
                "max_weight_kg": 80,
                "lots": lot_ref,
                "calendar_slots": "r-thurs",
            }, "operator")
        loading.register_task(conn, {
            "ref": cabinet_task_ref(i),
            "task_name": f"石湾大柜{i:02d}",
            "kind": "cabinet",
            "category": "cabinet",
            "station_ref": station_ref,
            "workstation": station_ref,
            "lot_ref": lot_ref,
            "buyer": f"大柜买家{i:02d}",
            "application_ref": f"application-cabinet-{i:02d}",
            "permit_ref": f"cabinet-pickup-cert-{i:02d}",
            "required_workers": 2,
            "duration_minutes": 30,
            "start_minute": loading.SHIFT_START,
            "finish_minute": loading.SHIFT_FINISH,
            "priority": 20,
            "urgency": "租车按小时收费",
        }, "operator")

    for i in range(1, STOOL_COUNT + 1):
        lot_ref = STOOL_LOT.format(i=i)
        station_ref = STOOL_STATION.format(i=i)
        if lots.current(conn, lot_ref) is None:
            lots.apply(conn, {
                "ref": lot_ref,
                "category": "stool",
                "material": "oak",
                "length_cm": 42,
                "depth_cm": 30,
                "ask": 150,
                "agreements": "permit-oak",
            }, "operator")
        if pickups.current(conn, station_ref) is None:
            pickups.apply(conn, {
                "ref": station_ref,
                "team": "石湾矮凳组",
                "safe_cm": 95,
                "max_weight_kg": 18,
                "lots": lot_ref,
                "calendar_slots": "r-thurs",
            }, "operator")
        loading.register_task(conn, {
            "ref": stool_task_ref(i),
            "task_name": f"石湾矮凳{i:02d}",
            "kind": "stool",
            "category": "stool",
            "station_ref": station_ref,
            "workstation": station_ref,
            "lot_ref": lot_ref,
            "buyer": f"矮凳买家{i:02d}",
            "application_ref": f"application-stool-{i:02d}",
            "permit_ref": f"stool-pickup-cert-{i:02d}",
            "required_workers": 1,
            "duration_minutes": 30,
            "start_minute": loading.SHIFT_START,
            "finish_minute": loading.SHIFT_FINISH,
            "priority": 10,
            "urgency": "买家要各自赶上回程船",
        }, "operator")

    return {"task_refs": all_task_refs()}


def _checks(initial: dict, after_leave: dict, leave_retry: dict,
            plan_retry: dict, both_leave: dict, direct_metrics: dict,
            dispatch_metrics: dict) -> list[dict[str, Any]]:
    lin_initial = initial["worker_assignments"].get(LIN, {})
    qing_initial = initial["worker_assignments"].get(QING, {})
    after_plan = after_leave["plan"]
    after_by_worker = after_plan["worker_assignments"]
    lin_after = after_by_worker.get(LIN, {})

    checks = [
        ("ten_goods_registered", len(initial["tasks"]) == 10,
         {"task_count": len(initial["tasks"])}),
        ("initial_lin_takes_first_stool",
         lin_initial.get("task_ref") == stool_task_ref(1), lin_initial),
        ("initial_qing_takes_second_stool",
         qing_initial.get("task_ref") == stool_task_ref(2), qing_initial),
        ("initial_both_stools_released",
         sorted(initial["released"]) == [stool_task_ref(1), stool_task_ref(2)],
         initial["released"]),
        ("initial_eight_cabinets_wait",
         sorted(initial["waiting"]) == [cabinet_task_ref(i) for i in range(1, 9)],
         initial["waiting"]),
        ("qing_leave_removes_qing_assignment",
         QING not in after_by_worker and after_plan["leave_workers"] == [QING],
         after_plan["leave_workers"]),
        ("lin_still_has_first_stool",
         lin_after.get("task_ref") == stool_task_ref(1), lin_after),
        ("after_leave_only_lin_stool_released",
         after_plan["released"] == [stool_task_ref(1)], after_plan["released"]),
        ("after_leave_second_stool_waits",
         stool_task_ref(2) in after_plan["waiting"], after_plan["waiting"]),
        ("leave_retry_is_duplicate", leave_retry.get("duplicate") is True,
         {"duplicate": leave_retry.get("duplicate"),
          "revision": leave_retry.get("plan", {}).get("revision")}),
        ("leave_retry_reuses_same_plan",
         leave_retry.get("plan", {}).get("revision") == 2
         and leave_retry.get("plan", {}).get("replayed") is True,
         leave_retry.get("plan", {})),
        ("plan_retry_does_not_redispatch", plan_retry.get("replayed") is True
         and plan_retry.get("revision") == 2,
         {"replayed": plan_retry.get("replayed"), "revision": plan_retry.get("revision")}),
        ("both_workers_leave_all_wait",
         both_leave["available_workers"] == [] and both_leave["assignments"] == []
         and both_leave["released"] == [] and len(both_leave["waiting"]) == 10,
         {"released": both_leave["released"], "waiting_count": len(both_leave["waiting"])}),
        ("direct_30_rounds_at_least_29_under_25ms",
         direct_metrics["fast_rounds"] >= 29,
         {"fast_rounds": direct_metrics["fast_rounds"],
          "median_ms": round(direct_metrics["median_ms"], 4),
          "max_ms": round(direct_metrics["max_ms"], 4)}),
        ("dispatch_30_rounds_at_least_29_under_25ms",
         dispatch_metrics["fast_rounds"] >= 29,
         {"fast_rounds": dispatch_metrics["fast_rounds"],
          "median_ms": round(dispatch_metrics["median_ms"], 4),
          "max_ms": round(dispatch_metrics["max_ms"], 4)}),
    ]
    return [{"name": name, "passed": bool(ok), "detail": detail}
            for name, ok, detail in checks]


def _dispatch_rounds(path: Path, refs: list[str], rounds: int = 30,
                     threshold_ms: float = 25.0) -> dict[str, Any]:
    # 预热连接池和语句缓存。
    for ref in refs:
        dispatch.invoke("inspect-workstation-staffing", {"ref": ref}, "viewer", str(path))
    durations: list[float] = []
    for _ in range(rounds):
        started = time.perf_counter()
        for ref in refs:
            dispatch.invoke("inspect-workstation-staffing", {"ref": ref}, "viewer", str(path))
        durations.append((time.perf_counter() - started) * 1000.0)
    fast = sum(duration < threshold_ms for duration in durations)
    ordered = sorted(durations)
    return {
        "rounds": rounds,
        "item_count": len(refs),
        "threshold_ms": threshold_ms,
        "fast_rounds": fast,
        "passed": fast >= rounds - 1,
        "min_ms": min(durations),
        "median_ms": statistics.median(durations),
        "p95_ms": ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))],
        "max_ms": max(durations),
        "durations_ms": [round(value, 4) for value in durations],
    }


def run(path: str | Path | None = None) -> dict[str, Any]:
    temporary_directory: tempfile.TemporaryDirectory | None = None
    if path is None:
        temporary_directory = tempfile.TemporaryDirectory(prefix="shiwan-loading-")
        db_path = Path(temporary_directory.name) / "shiwan.sqlite3"
    else:
        db_path = Path(path)

    try:
        with storage.transaction(db_path) as conn:
            built = build_scenario(conn)
            refs = built["task_refs"]

            initial = loading.plan_shift(
                conn, {"day": DAY, "workers": [LIN, QING]}, "operator"
            )
            leave_body = {
                "ref": QING_LEAVE_REF,
                "worker": QING,
                "day": DAY,
                "reason": "晚到请假记录：阿青这班来不了",
                "source": "石湾仓考勤",
            }
            leave_first = loading.record_leave(conn, leave_body, "operator")
            after_leave = leave_first

            leave_retry = loading.record_leave(conn, leave_body, "operator")
            plan_retry = loading.plan_shift(
                conn, {"day": DAY, "workers": [LIN, QING]}, "operator"
            )

            # 两人都请假的分支只在保存点中演练，回滚后保留“仅阿林搬一凳”的终态。
            conn.execute("SAVEPOINT both_workers_leave")
            both_leave = loading.plan_shift(conn, {
                "day": DAY,
                "workers": [LIN, QING],
                "leave_workers": [LIN, QING],
            }, "operator")
            conn.execute("ROLLBACK TO SAVEPOINT both_workers_leave")
            conn.execute("RELEASE SAVEPOINT both_workers_leave")

            direct_metrics = loading.staffing_rounds(conn, {
                "day": DAY, "refs": refs, "rounds": 30, "threshold_ms": 25.0,
            }, "viewer")

            counts = {
                "leave_records": conn.execute(
                    "SELECT COUNT(*) AS n FROM worker_leave_records WHERE ref=?",
                    (QING_LEAVE_REF,),
                ).fetchone()["n"],
                "active_assignments": conn.execute(
                    "SELECT COUNT(*) AS n FROM loading_assignments "
                    "WHERE plan_ref=? AND status='active'",
                    (initial["plan_ref"],),
                ).fetchone()["n"],
                "assignment_rows": conn.execute(
                    "SELECT COUNT(*) AS n FROM loading_assignments WHERE plan_ref=?",
                    (initial["plan_ref"],),
                ).fetchone()["n"],
                "plan_revisions": conn.execute(
                    "SELECT COUNT(*) AS n FROM loading_plans WHERE plan_ref=?",
                    (initial["plan_ref"],),
                ).fetchone()["n"],
            }

        dispatch_metrics = _dispatch_rounds(db_path, refs)
        checks = _checks(initial, after_leave, leave_retry, plan_retry,
                         both_leave, direct_metrics, dispatch_metrics)
        passed = all(check["passed"] for check in checks)
        return {
            "passed": passed,
            "scenario": "shiwan-loading-dispatch",
            "day": DAY,
            "window": {"start": "10:00", "finish": "10:30"},
            "workers": [LIN, QING],
            "goods": {"cabinets": CABINET_COUNT, "stools": STOOL_COUNT, "total": 10},
            "final_state": {
                "available_workers": [LIN],
                "active_assignment": {
                    "worker": LIN,
                    "task": stool_task_ref(1),
                    "workstation": STOOL_STATION.format(i=1),
                    "item": "石湾矮凳01",
                },
                "released": [stool_task_ref(1)],
                "waiting_next_shift": refs[:8] + [stool_task_ref(2)],
                "counts": counts,
            },
            "initial_plan": {
                "revision": initial["revision"],
                "released": initial["released"],
                "assignments": initial["assignments"],
            },
            "after_qing_leave": {
                "revision": after_leave["plan"]["revision"],
                "released": after_leave["plan"]["released"],
                "assignments": after_leave["plan"]["assignments"],
                "leave_receipt": leave_first["receipt"],
            },
            "performance": {
                "domain_same_connection": {
                    key: direct_metrics[key] for key in (
                        "fast_rounds", "rounds", "item_count", "threshold_ms",
                        "min_ms", "median_ms", "p95_ms", "max_ms")
                },
                "dispatch_interface": {
                    key: dispatch_metrics[key] for key in (
                        "fast_rounds", "rounds", "item_count", "threshold_ms",
                        "min_ms", "median_ms", "p95_ms", "max_ms")
                },
            },
            "checks": checks,
        }
    finally:
        if temporary_directory is not None:
            temporary_directory.cleanup()


def main() -> int:
    report = run()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
