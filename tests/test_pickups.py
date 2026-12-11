"""Business and revision contract for 装运工位签收配置."""
from domain import pickups
from runtime.errors import BusinessError
from tests.support import BusinessCase


class PickupsTests(BusinessCase):
    kind = 'pickups'

    def test_seeded_record_applies_domain_rules(self):
        row = pickups.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(row["status"], "current")
        self.assertEqual(row["revision"], 1)
        for field, expected in {'handling': 'pair', 'in_door': 1}.items():
            self.assertEqual(row[field], expected, field)

    def test_dirty_input_domain_branch(self):
        value = pickups.apply(self.conn, {**self.payload, **{'safe_cm': 40}, "ref": "dirty"}, "operator")
        for field, expected in {'in_door': 0}.items():
            self.assertEqual(value[field], expected)

    def test_rejects_field_of_wrong_type(self):
        payload = {**self.payload, "ref": "wrong-type", 'team': None}
        with self.assertRaises(BusinessError) as failure:
            pickups.apply(self.conn, payload, "operator")
        self.assertEqual(failure.exception.status, 400)
        self.assertIsNone(pickups.current(self.conn, "wrong-type"))

    def test_stale_editor_does_not_replace_current_revision(self):
        with self.assertRaises(BusinessError) as failure:
            pickups.apply(self.conn, self.payload, "operator")
        self.assertEqual(failure.exception.code, "stale_revision")
        self.assertEqual(pickups.current(self.conn, self.payload["ref"])["revision"], 1)

    def test_revision_chain_retains_source_and_paginates(self):
        ref = self.payload["ref"]
        row = pickups.apply(self.conn, {**self.payload, "expected_revision": 1, "source": "proof review"}, "operator")
        self.assertEqual((row["revision"], row["prior"], row["source"]), (2, 1, "proof review"))
        history = pickups.history(self.conn, {"ref": ref, "before_revision": 2, "limit": 1}, "operator")
        self.assertEqual([previous["revision"] for previous in history["revisions"]], [1])
        entries = pickups.available(self.conn, {"limit": 1}, "viewer")
        self.assertEqual(entries["after"], ref)
        self.assertFalse(pickups.available(self.conn, {"after": ref}, "viewer")["entries"])

    def test_withdrawal_closes_reference_and_erases_public_fields(self):
        ref = self.payload["ref"]
        result = pickups.withdraw(self.conn, {"ref": ref, "expected_revision": 1, "reason": "source withdrawn"}, "admin")
        self.assertEqual(result["revision"], 2)
        self.assertEqual(pickups.inspect(self.conn, {"ref": ref}, "viewer")["status"], "unavailable")
        self.assertEqual(pickups.available(self.conn, {}, "viewer")["entries"], [])
        with self.assertRaises(BusinessError) as failure:
            pickups.apply(self.conn, {**self.payload, "expected_revision": 2}, "operator")
        self.assertEqual(failure.exception.code, "withdrawn")

    def test_stale_parent_hides_derived_record(self):
        from domain import lots
        reference = self.payload['lots']
        lots.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "field correction"}, "admin")
        inspected = pickups.inspect(self.conn, {"ref": self.payload["ref"]}, "viewer")
        self.assertEqual(inspected, {"ref": self.payload["ref"], "revision": 1, "status": "unavailable"})
        self.assertEqual(pickups.available(self.conn, {}, "viewer")["entries"], [])

    def test_live_domain_outcome(self):
        from domain import consignment_recall

        result = consignment_recall.query(self.conn, {'query': 'oak desk', 'day': '2026-12-10', 'vehicle_width_cm': 90}, "viewer")
        for field, expected in {'status': 'available'}.items():
            self.assertEqual(result[field], expected, field)

    def test_live_dirty_request(self):
        from domain import consignment_recall

        result = consignment_recall.query(self.conn, {'query': 'oak desk', 'day': '2026-12-10', 'vehicle_width_cm': 35}, "viewer")
        for field, expected in {'status': 'empty', 'lots': []}.items():
            self.assertEqual(result[field], expected, field)

    def test_source_change_for_live_command(self):
        from domain import consignment_recall
        from domain.seed import MODULES, samples

        first_name = next(iter(MODULES))
        source = MODULES[first_name]
        reference = samples()[first_name]["ref"]
        source.withdraw(self.conn, {"ref": reference, "expected_revision": 1, "reason": "retracted"}, "admin")
        result = consignment_recall.query(self.conn, {'query': 'oak desk', 'day': '2026-12-10', 'vehicle_width_cm': 90}, "viewer")
        self.assertNotEqual(result, {'status': 'available'})
        self.assertNotEqual(result['status'], 'available')

    def test_hold_replays_same_buyer_but_blocks_other_buyer(self):
        from domain import consignment_recall as desk
        body = {'handoff':'lift-oak','day':'2026-12-10','buyer':'visitor-1','vehicle_width_cm':90,'lot_revision':1}
        first = desk.reserve(self.conn,body,'operator')
        self.assertEqual(desk.verify(self.conn,{'permit':first['permit']},'viewer')['status'],'collectable')
        self.assertEqual(desk.reserve(self.conn,body,'operator'),first)
        with self.assertRaises(BusinessError) as error:
            desk.reserve(self.conn,{**body,'buyer':'visitor-2'},'operator')
        self.assertEqual(error.exception.code,'reserved')

    def test_blocking_after_hold_invalidates_existing_permit_and_search(self):
        from domain import consignment_recall as desk
        body = {'handoff':'lift-oak','day':'2026-12-10','buyer':'visitor-1','vehicle_width_cm':90,'lot_revision':1}
        permit = desk.reserve(self.conn,body,'operator')['permit']
        hold = desk.block(self.conn,{'lot':'oak-desk','notice':'产权待核'},'admin')
        self.assertEqual(hold['revoked_permits'],1)
        self.assertEqual(desk.verify(self.conn,{'permit':permit},'viewer')['status'],'invalid')
        self.assertEqual(desk.query(self.conn,{**body,'query':'oak desk'},'viewer')['lots'],[])
