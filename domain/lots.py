"""寄售实测家具 · 移坐 · 旧家具寄售跨仓取货召回。"""

from domain.contract import require_text, require_int
from domain import agreements as agreements_module
from runtime.errors import BusinessError

CATEGORY_ALIASES = {
    'desk': 'desk', 'table': 'desk', '桌': 'desk', '桌子': 'desk',
    'bench': 'bench', 'long-bench': 'bench', '长凳': 'bench',
    'stool': 'stool', 'stools': 'stool', '矮凳': 'stool', '凳子': 'stool', '凳': 'stool',
    'shelf': 'shelf', '架子': 'shelf',
    'cabinet': 'cabinet', 'cabinets': 'cabinet', '大柜': 'cabinet',
    '柜子': 'cabinet', '柜': 'cabinet',
}
ALLOWED_CATEGORIES = {'desk', 'bench', 'stool', 'shelf', 'cabinet'}


def derive(conn, category, material, length_cm, depth_cm, ask, agreements):
    canonical_category = CATEGORY_ALIASES.get(category.strip(),
                                              CATEGORY_ALIASES.get(category.strip().casefold(), category))
    if canonical_category not in ALLOWED_CATEGORIES or ask < agreements['minimum_price']:
        raise BusinessError('Lot category or owner reserve reserve is not satisfied',code='domain_rejection')
    return {'transfer_width':min(length_cm,depth_cm),'label':f'{material.casefold()} {category}'}


def current(conn, reference):
    return conn.execute(
        "SELECT * FROM lots_current WHERE ref=?",
        (reference,),
    ).fetchone()


def read_live(conn, reference):
    row = current(conn, reference)
    if row is None or row["withdrawn"]:
        return None
    agreements = agreements_module.read_live(conn, row["agreements_ref"])
    if agreements is None or agreements["revision"] != row["agreements_revision"]:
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
    category = require_text(body, 'category')
    material = require_text(body, 'material')
    length_cm = require_int(body, 'length_cm', 1, 1000)
    depth_cm = require_int(body, 'depth_cm', 1, 600)
    ask = require_int(body, 'ask', 1, 1000000)
    agreements = agreements_module.read_live(conn, require_text(body, 'agreements', limit=80))
    if agreements is None:
        raise BusinessError("Unavailable agreements reference", code="stale_reference")
    outcome = derive(conn, category, material, length_cm, depth_cm, ask, agreements)
    record = {
        'category': category,
        'material': material,
        'length_cm': length_cm,
        'depth_cm': depth_cm,
        'ask': ask,
        'agreements_ref': agreements["ref"],
        'agreements_revision': agreements["revision"],
        **outcome,
    }
    save(conn, reference, observed + 1, 0, source, observed or None, record)
    return dict(current(conn, reference))


def save(conn, reference, revision, withdrawn, source, prior, record):
    conn.execute(
        "INSERT INTO lots_revisions (ref, revision, withdrawn, source, prior, category, material, length_cm, depth_cm, ask, transfer_width, label, agreements_ref, agreements_revision) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reference, revision, withdrawn, source, prior, *(record[k] for k in (
            'category',
            'material',
            'length_cm',
            'depth_cm',
            'ask',
            'transfer_width',
            'label',
            'agreements_ref',
            'agreements_revision',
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
        "SELECT * FROM lots_revisions WHERE ref=? AND revision<? ORDER BY revision DESC LIMIT ?",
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
        "SELECT ref FROM lots_current WHERE ref>? AND withdrawn=0 ORDER BY ref",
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
