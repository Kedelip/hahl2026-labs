"""A service only reads its own SQLite database. All amounts are integer cents."""
import json
import re
import sqlite3
from datetime import datetime, timezone

ORDER = "order-service"
SAGA = "orchestrator"
STOCK = "inventory-service"
PAY = "payment-service"
SERVICES = (ORDER, SAGA, STOCK, PAY)
DEST = {
    "order.created": SAGA, "inventory.reserved": SAGA, "inventory.rejected": SAGA,
    "payment.succeeded": SAGA, "payment.failed": SAGA, "inventory.released": SAGA,
    "Reserve": STOCK, "Release": STOCK, "Charge": PAY, "Complete": ORDER, "Cancel": ORDER,
}
TOPICS = {s: "lab05." + s for s in SERVICES}
PRICE = 1250
INITIAL = 10000
COMMON = """
CREATE TABLE IF NOT EXISTS inbox (
    message_id TEXT PRIMARY KEY, order_id TEXT, kind TEXT, handled_at TEXT);
CREATE TABLE IF NOT EXISTS outbox (
    message_id TEXT PRIMARY KEY, order_id TEXT, kind TEXT, payload TEXT,
    created_at TEXT, sent_at TEXT);
CREATE INDEX IF NOT EXISTS unsent ON outbox(sent_at);
CREATE TABLE IF NOT EXISTS history (
    order_id TEXT, at TEXT, signal TEXT, state TEXT, action TEXT);
CREATE INDEX IF NOT EXISTS timeline ON history(order_id);
"""
SCHEMA = {
    ORDER: """CREATE TABLE IF NOT EXISTS orders (
        order_id TEXT PRIMARY KEY, qty INTEGER, amount INTEGER, decline INTEGER,
        status TEXT, reason TEXT);""",
    SAGA: """CREATE TABLE IF NOT EXISTS sagas (
        order_id TEXT PRIMARY KEY, state TEXT, reason TEXT);""",
    STOCK: f"""CREATE TABLE IF NOT EXISTS stock (
        sku TEXT PRIMARY KEY, available INTEGER CHECK(available >= 0));
        INSERT OR IGNORE INTO stock VALUES ('BOOK', {INITIAL});
        CREATE TABLE IF NOT EXISTS reservations (
        order_id TEXT PRIMARY KEY, qty INTEGER, status TEXT);""",
    PAY: """CREATE TABLE IF NOT EXISTS payments (
        order_id TEXT PRIMARY KEY, amount INTEGER, status TEXT);
        CREATE TABLE IF NOT EXISTS charges (
        order_id TEXT PRIMARY KEY, amount INTEGER CHECK(amount > 0));""",
}
TABLES = {ORDER:["orders"], SAGA:["sagas"], STOCK:["reservations"], PAY:["payments","charges"]}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA synchronous=FULL")
    return db


def initialize(db, service):
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(COMMON + SCHEMA[service])


def log(db, oid, signal, state, action=None):
    db.execute("INSERT INTO history VALUES (?,?,?,?,?)", (oid, now(), signal, state, action))


def emit(db, order, kind, reason=None):
    # This saga issues each command or event type at most once per order.
    oid = order["order_id"]
    mid = oid + ":" + kind
    envelope = dict(id=mid, kind=kind, order=order, reason=reason)
    db.execute("INSERT INTO outbox VALUES (?,?,?,?,?,NULL)",
               (mid, oid, kind, json.dumps(envelope), now()))


def create(db, data):
    if not isinstance(data, dict) or set(data) - {"order_id", "qty", "decline"}:
        raise ValueError("Expected order_id, qty and optional decline")
    oid, qty, decline = data.get("order_id"), data.get("qty"), data.get("decline", False)
    if not isinstance(oid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", oid):
        raise ValueError("Invalid order_id")
    if type(qty) is not int or not 1 <= qty <= 1000000 or type(decline) is not bool:
        raise ValueError("qty must be 1..1000000 and decline must be boolean")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM orders WHERE order_id=?", (oid,)).fetchone()
        if row:
            if row["qty"] != qty or row["decline"] != decline:
                raise FileExistsError("order_id already used with different details")
            return dict(row), False
        amount = qty * PRICE
        db.execute("INSERT INTO orders VALUES (?,?,?,?,'PENDING',NULL)", (oid,qty,amount,decline))
        log(db, oid, "POST", "PENDING", "order.created")
        emit(db, dict(order_id=oid, qty=qty, amount=amount, decline=decline), "order.created")
        return dict(db.execute("SELECT * FROM orders WHERE order_id=?", (oid,)).fetchone()), True


# The two supplied diagrams combined. A missing transition means no effect.
TRANSITIONS = {
    (None, "order.created"): ("STARTED", "Reserve", None),
    ("STARTED", "inventory.reserved"): ("RESERVED", "Charge", None),
    ("STARTED", "inventory.rejected"): ("CANCELLED", "Cancel", "OUT_OF_STOCK"),
    ("RESERVED", "payment.succeeded"): ("COMPLETED", "Complete", None),
    ("RESERVED", "payment.failed"): ("COMPENSATING", "Release", "PAYMENT_FAILED"),
    ("COMPENSATING", "inventory.released"): ("CANCELLED", "Cancel", "PAYMENT_FAILED"),
}


def handle(db, service, msg, pause):
    kind, order = msg["kind"], msg["order"]
    oid = order["order_id"]
    if DEST[kind] != service:
        raise ValueError("Wrong service for " + kind)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("INSERT OR IGNORE INTO inbox VALUES (?,?,?,?)",
                          (msg["id"],oid,kind,now())).rowcount:
            log(db, oid, kind, "DUPLICATE")
            return
        if service == SAGA:
            row = db.execute("SELECT state FROM sagas WHERE order_id=?", (oid,)).fetchone()
            step = TRANSITIONS.get((row[0] if row else None, kind))
            if not step:
                log(db, oid, kind, "IGNORED")
                return
            state, action, reason = step
            db.execute("INSERT OR REPLACE INTO sagas VALUES (?,?,?)", (oid,state,reason))
            log(db, oid, kind, state, action)
            emit(db, order, action, reason)
        elif service == STOCK:
            if kind == "Reserve":
                if db.execute("SELECT 1 FROM reservations WHERE order_id=?", (oid,)).fetchone():
                    return
                qty = order["qty"]
                ok = db.execute("UPDATE stock SET available=available-? WHERE sku='BOOK' AND available>=?",
                                (qty,qty)).rowcount
                state = "RESERVED" if ok else "REJECTED"
                event = "inventory.reserved" if ok else "inventory.rejected"
                db.execute("INSERT INTO reservations VALUES (?,?,?)", (oid,qty,state))
                log(db, oid, kind, state, event)
                emit(db, order, event)
            else:
                row = db.execute("SELECT qty FROM reservations WHERE order_id=? AND status='RESERVED'",
                                 (oid,)).fetchone()
                if not row:
                    return
                db.execute("UPDATE reservations SET status='RELEASED' WHERE order_id=?", (oid,))
                db.execute("UPDATE stock SET available=available+? WHERE sku='BOOK'", (row[0],))
                log(db, oid, kind, "RELEASED", "inventory.released")
                emit(db, order, "inventory.released")
        elif service == PAY:
            if db.execute("SELECT 1 FROM payments WHERE order_id=?", (oid,)).fetchone():
                return
            # A local, transactional mock ledger. No external bank or card data.
            ok = not order["decline"]
            state = "SUCCEEDED" if ok else "FAILED"
            event = "payment.succeeded" if ok else "payment.failed"
            if ok:
                db.execute("INSERT INTO charges VALUES (?,?)", (oid,order["amount"]))
            db.execute("INSERT INTO payments VALUES (?,?,?)", (oid,order["amount"],state))
            log(db, oid, kind, state, event)
            emit(db, order, event)
        else:
            state = "COMPLETED" if kind == "Complete" else "CANCELLED"
            changed = db.execute("UPDATE orders SET status=?,reason=? WHERE order_id=? AND status='PENDING'",
                                 (state,msg.get("reason"),oid)).rowcount
            log(db, oid, kind, state if changed else "IGNORED")
        pause(oid, kind + ".before_commit")
    pause(oid, kind + ".after_commit")


def snapshot(db, service, oid):
    result = {}
    with db:
        db.execute("BEGIN")
        for table in TABLES[service] + ["inbox", "outbox", "history"]:
            columns = "message_id,kind,created_at,sent_at" if table == "outbox" else "*"
            result[table] = [dict(r) for r in db.execute(
                f"SELECT {columns} FROM {table} WHERE order_id=? ORDER BY rowid", (oid,))]
        if service == STOCK:
            result["available"] = db.execute("SELECT available FROM stock WHERE sku='BOOK'").fetchone()[0]
    return result

