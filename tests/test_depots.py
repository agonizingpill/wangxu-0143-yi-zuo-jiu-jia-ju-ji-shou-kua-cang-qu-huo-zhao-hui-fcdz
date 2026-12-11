"""Business and revision contract for 寄售交接仓."""
from domain import depots
from runtime.errors import BusinessError
from tests.support import BusinessCase


class DepotsTests(BusinessCase):
    kind = 'depots'

    def test_seeded_record_applies_domain_rules(self):
        row = depots.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(row["status"], "current")
        self.assertEqual(row["revision"], 1)
        for field, expected in {'vehicle_class': 'van', 'depot_name': '石湾仓'}.items():
            self.assertEqual(row[field], expected, field)

    def test_dirty_input_domain_branch(self):
        with self.assertRaises(BusinessError) as failure:
            depots.apply(self.conn, {**self.payload, **{'gate_cm': 60}, "ref": "dirty"}, "operator")
        self.assertEqual(failure.exception.code, "domain_rejection")
        self.assertIsNone(depots.current(self.conn, "dirty"))

    def test_rejects_field_of_wrong_type(self):
        payload = {**self.payload, "ref": "wrong-type", 'branch': None}
        with self.assertRaises(BusinessError) as failure:
            depots.apply(self.conn, payload, "operator")
        self.assertEqual(failure.exception.status, 400)
        self.assertIsNone(depots.current(self.conn, "wrong-type"))

    def test_stale_editor_does_not_replace_current_revision(self):
        with self.assertRaises(BusinessError) as failure:
            depots.apply(self.conn, self.payload, "operator")
        self.assertEqual(failure.exception.code, "stale_revision")
        self.assertEqual(depots.current(self.conn, self.payload["ref"])["revision"], 1)

    def test_revision_chain_retains_source_and_paginates(self):
        ref = self.payload["ref"]
        row = depots.apply(self.conn, {**self.payload, "expected_revision": 1, "source": "proof review"}, "operator")
        self.assertEqual((row["revision"], row["prior"], row["source"]), (2, 1, "proof review"))
        history = depots.history(self.conn, {"ref": ref, "before_revision": 2, "limit": 1}, "operator")
        self.assertEqual([previous["revision"] for previous in history["revisions"]], [1])
        entries = depots.available(self.conn, {"limit": 1}, "viewer")
        self.assertEqual(entries["after"], ref)
        self.assertFalse(depots.available(self.conn, {"after": ref}, "viewer")["entries"])

    def test_withdrawal_closes_reference_and_erases_public_fields(self):
        ref = self.payload["ref"]
        result = depots.withdraw(self.conn, {"ref": ref, "expected_revision": 1, "reason": "source withdrawn"}, "admin")
        self.assertEqual(result["revision"], 2)
        self.assertEqual(depots.inspect(self.conn, {"ref": ref}, "viewer")["status"], "unavailable")
        self.assertEqual(depots.available(self.conn, {}, "viewer")["entries"], [])
        with self.assertRaises(BusinessError) as failure:
            depots.apply(self.conn, {**self.payload, "expected_revision": 2}, "operator")
        self.assertEqual(failure.exception.code, "withdrawn")
