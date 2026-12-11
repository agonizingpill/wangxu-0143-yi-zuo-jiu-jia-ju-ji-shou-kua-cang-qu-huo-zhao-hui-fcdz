"""寄售物权协议 · 移坐 · 旧家具寄售跨仓取货召回。"""

from domain.contract import require_text, require_int, require_bool
from domain import depots as depots_module
from runtime.errors import BusinessError


def derive(conn, client, minimum_price, sale_allowed, depots):
    if len(client)<2:
        raise BusinessError('Missing source for a consigned lot',code='domain_rejection')
    return {'agreement_state':'listed' if sale_allowed else 'paused','venue':depots['depot_name']}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM agreements_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    depots = depots_module.read_live(conn, row["depots_ref"])
    if depots is None or depots["revision"] != row["depots_revision"]:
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
    client = require_text(body, 'client')
    minimum_price = require_int(body, 'minimum_price', 1, 1000000)
    sale_allowed = require_bool(body, 'sale_allowed')
    depots = depots_module.read_live(conn, require_text(body, 'depots', limit=80))
    if depots is None:
        raise BusinessError("Unavailable depots reference", code="stale_reference")
    outcome = derive(conn, client, minimum_price, sale_allowed, depots)
    record = {
        'client': client,
        'minimum_price': minimum_price,
        'sale_allowed': sale_allowed,
        'depots_ref': depots["ref"],
        'depots_revision': depots["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO agreements_revisions (ref, revision, withdrawn, source, prior, client, minimum_price, sale_allowed, agreement_state, venue, depots_ref, depots_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'client',
            'minimum_price',
            'sale_allowed',
            'agreement_state',
            'venue',
            'depots_ref',
            'depots_revision',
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
    return {**dict(row), "status": "current" if active is not None else "unavailable"}


def history(conn, body, role):
    reference = require_text(body, "ref", limit=80)
    prior_to = require_int(body, "before_revision", 1, 1000000001, default=1000000001)
    maximum = require_int(body, "limit", 1, 100, default=25)
    rows = conn.execute(
        "SELECT * FROM agreements_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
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
        "SELECT ref FROM agreements_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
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
