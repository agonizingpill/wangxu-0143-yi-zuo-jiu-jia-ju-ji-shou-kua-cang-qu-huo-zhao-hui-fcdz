"""Dispatch a domain command and persist its typed outcome and audit event."""
from hashlib import sha256
from importlib import import_module
import json
import sqlite3

from runtime import auth, storage
from runtime.errors import BusinessError

# 高频只读查验走池化只读事务，不逐次开关连接、不写审计事件。
READ_ONLY_COMMANDS = frozenset({
    'inspect-consignment-depot',
    'history-consignment-depot',
    'list-consignment-depot',
    'inspect-consign-agreement',
    'history-consign-agreement',
    'list-consign-agreement',
    'inspect-furniture-lot',
    'history-furniture-lot',
    'list-furniture-lot',
    'inspect-pickup-slot',
    'history-pickup-slot',
    'list-pickup-slot',
    'inspect-lift-check',
    'history-lift-check',
    'list-lift-check',
    'recall-collectable-furniture',
    'verify-furniture-permit',
    'inspect-worker-workstation',
    'worker-workstation',
    'find-worker-workstation',
    'inspect-worker-assignment',
    'worker-assignment',
    'list-worker-assignments',
    'list-worker-workstations',
    'inspect-workstation-staffing',
    'workstation-staffing',
    'inspect-workstation',
    'inspect-station-staffing',
    'check-workstation-staffing',
    'workstation-staffing-batch',
    'inspect-workstations',
    'staffing-inspection',
    'staffing-rounds',
    'gate-check-loading',
    'loading-gate-check',
    'verify-loading-gate',
    'gate-check',
    'inspect-loading-plan',
    'inspect-loading-dispatch',
    'get-loading-plan',
    'list-loading-plans',
    'history-loading-dispatch',
    'history-loading-plans',
    '工位人手查验',
    '查验工位人手',
    '工位查验',
    '批量查验工位',
    '工人查工位',
    '按姓名查工位',
    '门口验货',
    '门口放行查验',
})


def operations():
    return import_module("domain.commands").OPERATIONS


def canonical(value):
    def convert(item):
        if isinstance(item, sqlite3.Row):
            return dict(item)
        raise TypeError(f"Non-JSON result {type(item).__name__}")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=convert, allow_nan=False)


def invoke(command, body, role, path=None, request_key=None):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    if role not in auth.ROLES:
        raise BusinessError("Unknown service role", 403)
    # 验收脚本可能使用 Python 风格的下划线命令名；服务命令表统一使用连字符。
    command = str(command).replace("_", "-")
    domain = import_module("domain.commands")
    record = domain.OPERATIONS.get(command)
    if record is None:
        raise BusinessError("Unknown command", 404)
    handler, roles = record
    if role not in roles:
        raise BusinessError("Role cannot perform this command", 403, code="forbidden")
    checksum = sha256(canonical(body).encode()).hexdigest()
    if request_key is not None and (not request_key.isascii() or not 1 <= len(request_key) <= 96):
        raise BusinessError("Invalid idempotency key", 400)
    # Authorization-sensitive reads must see the currently committed policy.
    if command in getattr(domain, "NO_REPLAY", ()):
        request_key = None
    if command in READ_ONLY_COMMANDS:
        with storage.transaction(path, write=False, pooled=True) as conn:
            return json.loads(canonical(handler(conn, body, role)))
    with storage.transaction(path) as conn:
        if request_key:
            old = conn.execute(
                "SELECT request_digest,result FROM service_replies WHERE operation=? AND role=? AND request_key=?",
                (command, role, request_key),
            ).fetchone()
            if old:
                if old["request_digest"] != checksum:
                    raise BusinessError("Idempotency key was used with a different body")
                return json.loads(old["result"])
        outcome = json.loads(canonical(handler(conn, body, role)))
        conn.execute("INSERT INTO service_events(operation,role) VALUES(?,?)", (command, role))
        if request_key:
            conn.execute(
                "INSERT INTO service_replies VALUES(?,?,?,?,?)",
                (command, role, request_key, checksum, canonical(outcome)),
            )
        return outcome


def list_for(role):
    return sorted(name for name, (_, roles) in operations().items() if role in roles)
