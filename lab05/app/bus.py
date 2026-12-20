"""Two transports. Docker uses Kafka. The offline test harness uses a local journal."""
import json
import sqlite3
import time
from .model import TOPICS, DEST


class KafkaBus:
    def __init__(self, service, broker):
        from confluent_kafka import Producer, Consumer
        self.sender = Producer({"bootstrap.servers":broker, "enable.idempotence":True,
                                "acks":"all", "message.timeout.ms":15000})
        self.receiver = Consumer({"bootstrap.servers":broker, "group.id":"lab05-" + service,
                                  "enable.auto.commit":False, "enable.auto.offset.store":False,
                                  "auto.offset.reset":"earliest", "session.timeout.ms":10000,
                                  "max.poll.interval.ms":300000})
        self.receiver.subscribe([TOPICS[service]])

    def send(self, msg):
        result = []
        self.sender.produce(TOPICS[DEST[msg["kind"]]], key=msg["order"]["order_id"],
                            value=json.dumps(msg), on_delivery=lambda err, record: result.append(err))
        if self.sender.flush(20) or not result or result[0] is not None:
            raise RuntimeError(f"Delivery uncertain: {result}")

    def receive(self):
        record = self.receiver.poll(0.1)
        if record is None:
            return None
        if record.error():
            raise RuntimeError(record.error())
        return record, json.loads(record.value())

    def ack(self, record):
        offsets = self.receiver.commit(message=record, asynchronous=False)
        if any(tp.error is not None for tp in offsets):
            raise RuntimeError(f"Offset commit failed: {offsets}")

    def close(self):
        self.receiver.close()


class LocalJournal:
    """One reader per destination. Separate from all business databases."""
    def __init__(self, service, path):
        self.service = service
        self.db = sqlite3.connect(path, timeout=15)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS messages (seq INTEGER PRIMARY KEY, dest TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS positions (dest TEXT PRIMARY KEY, seq INTEGER);
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO positions VALUES (?,0)", (service,))

    def send(self, msg):
        with self.db:
            self.db.execute("INSERT INTO messages(dest,body) VALUES (?,?)",
                            (DEST[msg["kind"]], json.dumps(msg)))

    def receive(self):
        row = self.db.execute("""SELECT seq,body FROM messages WHERE dest=? AND
           seq>(SELECT seq FROM positions WHERE dest=?) ORDER BY seq LIMIT 1""",
                              (self.service,self.service)).fetchone()
        if row:
            return row[0], json.loads(row[1])
        time.sleep(0.025)

    def ack(self, record):
        with self.db:
            self.db.execute("UPDATE positions SET seq=? WHERE dest=?", (record,self.service))

    def close(self):
        self.db.close()

