"""Acceptance tests for the Shiwan loading, leave and staffing performance story."""

import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from domain import loading_dispatch as loading
from domain.shiwan_scenario import (
    DAY,
    LIN,
    QING,
    QING_LEAVE_REF,
    STOOL_COUNT,
    build_scenario,
    cabinet_task_ref,
    stool_task_ref,
)
from runtime import dispatch, storage, web
from runtime.errors import BusinessError


class LoadingDispatchTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.path = Path(self.directory) / "loading.sqlite3"
        with storage.transaction(self.path) as conn:
            self.built = build_scenario(conn)
        self.refs = self.built["task_refs"]
        self.assertEqual(len(self.refs), 10)

    def plan_body(self, **overrides):
        body = {"day": DAY, "workers": [LIN, QING]}
        body.update(overrides)
        return body

    def test_story_assignment_leave_retry_and_gate_result(self):
        with storage.transaction(self.path) as conn:
            initial = loading.plan_shift(conn, self.plan_body(), "operator")
            self.assertEqual(initial["revision"], 1)
            self.assertEqual(
                initial["worker_assignments"][LIN]["task_ref"],
                stool_task_ref(1),
            )
            self.assertEqual(
                initial["worker_assignments"][QING]["task_ref"],
                stool_task_ref(2),
            )
            self.assertEqual(initial["released"], [stool_task_ref(1), stool_task_ref(2)])
            self.assertEqual(
                sorted(initial["waiting"]),
                [cabinet_task_ref(i) for i in range(1, 9)],
            )

            leave_body = {
                "ref": QING_LEAVE_REF,
                "worker": QING,
                "day": DAY,
                "reason": "阿青这班来不了",
            }
            first_leave = loading.record_leave(conn, leave_body, "operator")
            self.assertFalse(first_leave["duplicate"])
            after = first_leave["plan"]
            self.assertEqual(after["revision"], 2)
            self.assertEqual(after["leave_workers"], [QING])
            self.assertEqual(list(after["worker_assignments"]), [LIN])
            self.assertEqual(
                after["worker_assignments"][LIN]["task_ref"], stool_task_ref(1)
            )
            self.assertEqual(after["released"], [stool_task_ref(1)])
            self.assertIn(stool_task_ref(2), after["waiting"])

            retry_leave = loading.record_leave(conn, leave_body, "operator")
            self.assertTrue(retry_leave["duplicate"])
            self.assertTrue(retry_leave["plan"]["replayed"])
            retry_plan = loading.plan_shift(conn, self.plan_body(), "operator")
            self.assertTrue(retry_plan["replayed"])
            self.assertEqual(retry_plan["revision"], 2)

            lin_view = loading.inspect_worker(conn, {"worker": "林", "day": DAY}, "viewer")
            self.assertEqual(lin_view["worker"], LIN)
            self.assertEqual(lin_view["task_ref"], stool_task_ref(1))
            self.assertEqual(lin_view["workstation_ref"], "shiwan-lift-stool-01")

            qing_view = loading.inspect_worker(conn, {"worker": "qing", "day": DAY}, "viewer")
            self.assertTrue(qing_view["on_leave"])
            self.assertFalse(qing_view["assigned"])

            stool_two = loading.staffing_view(
                conn, {"ref": stool_task_ref(2)}, "viewer"
            )
            self.assertEqual(stool_two["staffing_count"], 0)
            self.assertFalse(stool_two["sufficient"])
            cabinet_one = loading.staffing_view(
                conn, {"ref": cabinet_task_ref(1)}, "viewer"
            )
            self.assertEqual(cabinet_one["required_workers"], 2)
            self.assertEqual(cabinet_one["staffing_count"], 0)
            self.assertFalse(cabinet_one["sufficient"])

        with storage.connect(self.path) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM worker_leave_records WHERE ref=?",
                    (QING_LEAVE_REF,),
                ).fetchone()["n"],
                1,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM loading_assignments "
                    "WHERE plan_ref=? AND status='active'",
                    ("loading-plan:20261210:0600-0630",),
                ).fetchone()["n"],
                1,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM loading_plans WHERE plan_ref=?",
                    ("loading-plan:20261210:0600-0630",),
                ).fetchone()["n"],
                2,
            )
            released = conn.execute(
                "SELECT task_ref FROM gate_release_decisions "
                "WHERE day=? AND status='released' ORDER BY task_ref",
                (DAY,),
            ).fetchall()
            self.assertEqual([row["task_ref"] for row in released], [stool_task_ref(1)])

    def test_both_workers_on_leave_means_all_wait_next_shift(self):
        with storage.transaction(self.path) as conn:
            result = loading.plan_shift(conn, self.plan_body(
                leave_workers=[LIN, QING]
            ), "operator")
            self.assertEqual(result["available_workers"], [])
            self.assertEqual(result["assignments"], [])
            self.assertEqual(result["released"], [])
            self.assertEqual(len(result["waiting"]), 10)

    def test_dispatch_command_aliases_roles_and_bare_retry_idempotency(self):
        with self.assertRaises(BusinessError) as forbidden:
            dispatch.invoke("assign-workers", self.plan_body(), "viewer", self.path)
        self.assertEqual(forbidden.exception.code, "forbidden")

        first = dispatch.invoke(
            "assign-workers", self.plan_body(), "operator", self.path
        )
        self.assertEqual(first["released"], [stool_task_ref(1), stool_task_ref(2)])
        second = dispatch.invoke(
            "assign-workers", self.plan_body(), "operator", self.path
        )
        self.assertTrue(second["replayed"])
        self.assertEqual(second["revision"], first["revision"])

        with storage.connect(self.path) as conn:
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) AS n FROM loading_assignments "
                    "WHERE status='active'"
                ).fetchone()["n"],
                STOOL_COUNT,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) AS n FROM loading_plans").fetchone()["n"],
                1,
            )

        # 同 Idempotency-Key + 同体回放；换体则冲突。
        keyed_first = dispatch.invoke(
            "record-leave",
            {"ref": "keyed-qing-leave", "worker": QING, "day": DAY, "reason": "keyed"},
            "operator", self.path, request_key="leave-retry-key",
        )
        keyed_retry = dispatch.invoke(
            "record-leave",
            {"ref": "keyed-qing-leave", "worker": QING, "day": DAY, "reason": "keyed"},
            "operator", self.path, request_key="leave-retry-key",
        )
        self.assertEqual(keyed_first, keyed_retry)
        with self.assertRaises(BusinessError) as conflict:
            dispatch.invoke(
                "record-leave",
                {"ref": "keyed-qing-leave", "worker": QING, "day": DAY, "reason": "changed"},
                "operator", self.path, request_key="leave-retry-key",
            )
        self.assertEqual(conflict.exception.status, 409)

    def test_ten_workstation_inspection_rounds_meet_25_ms_budget(self):
        # 先派工，使查验接口读到完整的当班人手视图。
        dispatch.invoke("assign-workers", self.plan_body(), "operator", self.path)
        for ref in self.refs:
            dispatch.invoke(
                "inspect-workstation-staffing", {"ref": ref}, "viewer", self.path
            )

        durations = []
        for _ in range(30):
            started = time.perf_counter()
            for ref in self.refs:
                view = dispatch.invoke(
                    "inspect-workstation-staffing", {"ref": ref}, "viewer", self.path
                )
                self.assertIn("staffing_count", view)
            durations.append((time.perf_counter() - started) * 1000)

        fast = sum(duration < 25.0 for duration in durations)
        self.assertGreaterEqual(
            fast, 29,
            f"only {fast}/30 rounds under 25ms: {[round(x, 2) for x in durations]}",
        )

        batch = dispatch.invoke(
            "workstation-staffing-batch", {"refs": self.refs}, "viewer", self.path
        )
        self.assertEqual(batch["count"], 10)
        self.assertEqual(batch["sufficient_count"], 2)

    def test_python_style_and_chinese_command_aliases(self):
        plan = dispatch.invoke("assign_workers", self.plan_body(), "operator", self.path)
        self.assertEqual(plan["released"], [stool_task_ref(1), stool_task_ref(2)])
        staffing = dispatch.invoke(
            "工位人手查验", {"ref": stool_task_ref(1)}, "viewer", self.path
        )
        self.assertEqual(staffing["staffing_count"], 1)
        self.assertTrue(staffing["sufficient"])
        worker = dispatch.invoke(
            "工人查工位", {"worker": LIN}, "viewer", self.path
        )
        self.assertEqual(worker["task_ref"], stool_task_ref(1))

    def test_worker_lookup_alias_module_is_available(self):
        from domain import worker_dispatch, shiwan_dispatch, workstation_staffing

        with storage.transaction(self.path) as conn:
            loading.plan_shift(conn, self.plan_body(), "operator")
            self.assertEqual(
                worker_dispatch.inspect_worker(
                    conn, {"worker": "阿林"}, "viewer"
                )["task_ref"],
                stool_task_ref(1),
            )
            self.assertEqual(
                shiwan_dispatch.plan_shift(conn, self.plan_body(), "operator")["replayed"],
                True,
            )
            batch = workstation_staffing.staffing_batch(
                conn, {"day": DAY}, "viewer"
            )
            self.assertEqual(batch["count"], 10)


class LoadingHttpTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.path = Path(self.directory) / "http-loading.sqlite3"
        with storage.transaction(self.path) as conn:
            build_scenario(conn)
        self._old_db = os.environ.get("SERVICE_DATABASE")
        os.environ["SERVICE_DATABASE"] = str(self.path)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self._old_db is None:
            os.environ.pop("SERVICE_DATABASE", None)
        else:
            os.environ["SERVICE_DATABASE"] = self._old_db

    def http(self, method, path, body=None, token=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read().decode())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode())

    def test_http_dispatch_leave_and_staffing_interface(self):
        status, session = self.http("POST", "/session", {
            "role": "operator", "password": "operator-demo"
        })
        self.assertEqual(status, 200, session)
        token = session["token"]

        status, plan = self.http("POST", "/commands/assign-workers", {
            "day": DAY, "workers": [LIN, QING]
        }, token)
        self.assertEqual(status, 200, plan)
        self.assertEqual(plan["released"], [stool_task_ref(1), stool_task_ref(2)])

        status, leave = self.http("POST", "/commands/record-leave", {
            "ref": QING_LEAVE_REF, "worker": QING, "day": DAY, "reason": "晚到"
        }, token)
        self.assertEqual(status, 200, leave)
        self.assertEqual(leave["plan"]["released"], [stool_task_ref(1)])

        status, lin = self.http("POST", "/commands/worker-workstation", {
            "worker": LIN, "day": DAY
        }, token)
        self.assertEqual(status, 200, lin)
        self.assertEqual(lin["task_ref"], stool_task_ref(1))

        status, staffing = self.http("POST", "/commands/inspect-workstation-staffing", {
            "refs": [cabinet_task_ref(1), stool_task_ref(1), stool_task_ref(2)]
        }, token)
        self.assertEqual(status, 200, staffing)
        self.assertEqual(staffing["count"], 3)
        self.assertEqual(staffing["sufficient_count"], 1)

        status, unauthorized = self.http(
            "POST", "/commands/assign-workers", {"day": DAY}
        )
        self.assertEqual(status, 401, unauthorized)


if __name__ == "__main__":
    unittest.main(verbosity=2)
