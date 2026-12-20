"""Run one role per process. HTTP is for creation, observation and test controls."""
import json
import os
import signal
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from . import model
from .bus import LocalJournal, KafkaBus


class Hooks:
    """One-shot test barrier. A hard restart discards the in-memory barrier."""
    def __init__(self):
        self.target = self.waiting = None
        self.resume = threading.Event()

    def control(self, data):
        if data.get("resume"):
            self.resume.set()
            return
        if self.target or self.waiting:
            raise ValueError("A barrier is already armed")
        self.resume.clear()
        self.target = (data["order_id"], data["point"])

    def pause(self, oid, point):
        if self.target != (oid, point):
            return
        self.target = None
        self.waiting = (oid, point)
        print("Paused", self.waiting, flush=True)
        if not self.resume.wait(150):
            raise TimeoutError("Test barrier expired")
        self.waiting = None


def handler(service, path, hooks, transport):
    class API(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                return self.reply(200, dict(service=service, transport=transport, waiting=hooks.waiting))
            if self.path.startswith("/state/"):
                with closing(model.connect(path)) as db:
                    return self.reply(200, model.snapshot(db,service,self.path[7:]))
            if service == model.ORDER and self.path.startswith("/orders/"):
                with closing(model.connect(path)) as db:
                    row = db.execute("SELECT * FROM orders WHERE order_id=?", (self.path[8:],)).fetchone()
                    return self.reply(200, dict(row)) if row else self.reply(404, {"error":"unknown order"})
            self.reply(404, {})

        def do_POST(self):
            try:
                size = int(self.headers.get("Content-Length",0))
                if not 0 < size <= 4096:
                    raise ValueError("Invalid request size")
                data = json.loads(self.rfile.read(size))
                if self.path == "/orders" and service == model.ORDER:
                    with closing(model.connect(path)) as db:
                        result, new = model.create(db, data)
                    return self.reply(202 if new else 200, result)
                if self.path == "/test/barrier" and os.getenv("LAB_TESTING") == "1":
                    hooks.control(data)
                    return self.reply(200, {"ok":True})
                self.reply(404, {})
            except FileExistsError as exc:
                self.reply(409, {"error":str(exc)})
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                self.reply(400, {"error":str(exc)})
    return API


def publish_one(db, bus, pause):
    row = db.execute("SELECT * FROM outbox WHERE sent_at IS NULL ORDER BY rowid LIMIT 1").fetchone()
    if not row:
        return
    bus.send(json.loads(row["payload"]))
    pause(row["order_id"], row["kind"] + ".after_publish")
    with db:
        db.execute("UPDATE outbox SET sent_at=? WHERE message_id=?", (model.now(),row["message_id"]))
    print(model.now(), "SENT", row["message_id"], flush=True)


def main():
    role = os.environ["SERVICE"]
    dbpath = Path(os.getenv("DATA_DIR","/data")) / "state.db"
    dbpath.parent.mkdir(parents=True, exist_ok=True)
    db = model.connect(dbpath)
    model.initialize(db, role)
    journal = os.getenv("LOCAL_TEST_JOURNAL")
    if journal and os.getenv("LAB_TESTING") != "1":
        raise RuntimeError("The offline journal is only available to tests")
    bus = LocalJournal(role,journal) if journal else KafkaBus(role,os.getenv("BROKER","kafka:9092"))
    hooks = Hooks()
    stop = threading.Event()
    def halt(*_):
        stop.set()
        hooks.resume.set()
    signal.signal(signal.SIGTERM, halt)
    signal.signal(signal.SIGINT, halt)
    api = ThreadingHTTPServer(("127.0.0.1" if journal else "0.0.0.0", int(os.getenv("PORT","8050"))),
                              handler(role, dbpath, hooks, "local-journal" if journal else "kafka"))
    threading.Thread(target=api.serve_forever,daemon=True).start()
    try:
        while not stop.is_set():
            publish_one(db, bus, hooks.pause)
            item = bus.receive()
            if item is not None:
                record, msg = item
                model.handle(db, role, msg, hooks.pause)
                bus.ack(record)
                print(model.now(),role,"HANDLED",msg["id"],flush=True)
    finally:
        # A failed handler ends the process. Never commit a later offset past a failed one.
        api.shutdown()
        api.server_close()
        bus.close()
        db.close()


if __name__ == "__main__":
    main()

