"""CLI and HTTP command table for 移坐 · 旧家具寄售跨仓取货召回."""
from domain import depots, agreements, lots, calendar_slots, pickups

ALL = ("viewer", "operator", "admin")
TEAM = ("operator", "admin")
ADMIN = ("admin",)

OPERATIONS = {
    'consignment-depot': (depots.apply, TEAM),
    'inspect-consignment-depot': (depots.inspect, ALL),
    'history-consignment-depot': (depots.history, TEAM),
    'withdraw-consignment-depot': (depots.withdraw, ADMIN),
    'list-consignment-depot': (depots.available, ALL),
    'consign-agreement': (agreements.apply, TEAM),
    'inspect-consign-agreement': (agreements.inspect, ALL),
    'history-consign-agreement': (agreements.history, TEAM),
    'withdraw-consign-agreement': (agreements.withdraw, ADMIN),
    'list-consign-agreement': (agreements.available, ALL),
    'furniture-lot': (lots.apply, TEAM),
    'inspect-furniture-lot': (lots.inspect, ALL),
    'history-furniture-lot': (lots.history, TEAM),
    'withdraw-furniture-lot': (lots.withdraw, ADMIN),
    'list-furniture-lot': (lots.available, ALL),
    'pickup-slot': (calendar_slots.apply, TEAM),
    'inspect-pickup-slot': (calendar_slots.inspect, ALL),
    'history-pickup-slot': (calendar_slots.history, TEAM),
    'withdraw-pickup-slot': (calendar_slots.withdraw, ADMIN),
    'list-pickup-slot': (calendar_slots.available, ALL),
    'lift-check': (pickups.apply, TEAM),
    'inspect-lift-check': (pickups.inspect, ALL),
    'history-lift-check': (pickups.history, TEAM),
    'withdraw-lift-check': (pickups.withdraw, ADMIN),
    'list-lift-check': (pickups.available, ALL),
}

# Reads and policy-sensitive outcomes observe the newest upstream versions.
NO_REPLAY = frozenset({
    'inspect-consignment-depot',
    'history-consignment-depot',
    'withdraw-consignment-depot',
    'list-consignment-depot',
    'consign-agreement',
    'inspect-consign-agreement',
    'history-consign-agreement',
    'withdraw-consign-agreement',
    'list-consign-agreement',
    'furniture-lot',
    'inspect-furniture-lot',
    'history-furniture-lot',
    'withdraw-furniture-lot',
    'list-furniture-lot',
    'pickup-slot',
    'inspect-pickup-slot',
    'history-pickup-slot',
    'withdraw-pickup-slot',
    'list-pickup-slot',
    'lift-check',
    'inspect-lift-check',
    'history-lift-check',
    'withdraw-lift-check',
    'list-lift-check',
})


from domain import consignment_recall
OPERATIONS['recall-collectable-furniture'] = (consignment_recall.query, ('viewer', 'operator', 'admin'))
NO_REPLAY = NO_REPLAY | {'recall-collectable-furniture'}


OPERATIONS['reserve-furniture-collection'] = (consignment_recall.reserve, TEAM)
OPERATIONS['block-furniture-sale'] = (consignment_recall.block, ADMIN)
OPERATIONS['verify-furniture-permit'] = (consignment_recall.verify, ALL)
NO_REPLAY = NO_REPLAY | {'reserve-furniture-collection','verify-furniture-permit'}
