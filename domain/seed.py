"""Install stable fixtures and replay the actual command handlers."""
import json
from pathlib import Path

from domain import depots, agreements, lots, calendar_slots, pickups
from domain import consignment_recall
from runtime.errors import BusinessError

DATA = Path(__file__).resolve().parents[1] / "fixtures" / "desk.json"
MODULES = {
    'depots': depots,
    'agreements': agreements,
    'lots': lots,
    'calendar_slots': calendar_slots,
    'pickups': pickups,
}


def samples():
    return json.loads(DATA.read_text(encoding="utf-8"))


def seed(conn):
    source = samples()
    for key, module in MODULES.items():
        record = source[key]
        if module.current(conn, record["ref"]) is None:
            module.apply(conn, record, "operator")
    return {"examples": len(source), "desk": 'lift-oak'}


def demo(conn):
    source = samples()
    target = source['pickups']["ref"]
    online = consignment_recall.query(conn, {'query': 'oak desk', 'day': '2026-12-10', 'vehicle_width_cm': 90}, 'viewer')
    clean = pickups.inspect(conn, {"ref": target}, "viewer")
    changed = {**source['pickups'], **{'safe_cm': 40}, "ref": "correction-example"}
    dirty = pickups.apply(conn, changed, "operator")
    reference = source['depots']["ref"]
    stop = depots.withdraw(conn, {"ref": reference, "expected_revision": 1, "reason": "source change"}, "admin")
    now = pickups.inspect(conn, {"ref": target}, "viewer")
    return {"online": online, "result": clean, "dirty": dirty, "source_revision": stop, "current_view": now}
