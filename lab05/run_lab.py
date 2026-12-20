"""Run from the lab05 folder. Standard library only, on the host."""
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, Request
from urllib.error import HTTPError, URLError

from app.model import SERVICES, ORDER, SAGA, STOCK, PAY, PRICE, now

ROOT = Path(__file__).resolve().parent
HTTP = build_opener(ProxyHandler({}))
# name, service held, point, service killed, decline, quantity
CASES = [
    ("happy", None, None, None, False, 2),
    ("out-of-stock", None, None, None, False, 100000),
    ("declined", None, None, None, True, 2),
    ("payment-down-during-reserve", STOCK, "Reserve.before_commit", PAY, False, 2),
    ("crash-during-charge", PAY, "Charge.before_commit", PAY, False, 2),
    ("crash-after-charge", PAY, "Charge.after_commit", PAY, False, 2),
    ("duplicate-payment-event", PAY, "payment.succeeded.after_publish", PAY, False, 2),
    ("inventory-during-release", STOCK, "Release.before_commit", STOCK, True, 2),
    ("orchestrator-after-reserve", SAGA, "inventory.reserved.after_commit", SAGA, False, 2),
    ("order-before-completion", ORDER, "Complete.before_commit", ORDER, False, 2),
]


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def wait(test, description, timeout=90):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        try:
            last = test()
            if last:
                return last
        except HTTPError:
            raise
        except (URLError, OSError) as exc:
            last = str(exc)
        time.sleep(0.2)
    raise TimeoutError(f"{description}: {last}")


def docker(*args):
    p = subprocess.run(["docker", *args], cwd=ROOT, capture_output=True,
                       encoding="utf-8", errors="replace", timeout=90)
    if p.returncode:
        raise RuntimeError(f"docker {' '.join(args)}: {p.stderr or p.stdout}")
    return p.stdout.strip()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


class Lab:
    def __init__(self, local, folder):
        self.local = local
        self.folder = folder
        self.tmp = tempfile.TemporaryDirectory() if local else None
        self.ports = {s:8050+i for i,s in enumerate(SERVICES)}
        self.children = {}
        self.down = {}
        self.events = []
        self.mode = "local-journal" if local else "kafka"

    def note(self, action, **data):
        item = dict(at=now(), action=action, **data)
        self.events.append(item)
        with (self.folder/"timeline.jsonl").open("a",encoding="utf-8") as f:
            print(json.dumps(item),file=f)

    def call(self, service, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        url = f"http://127.0.0.1:{self.ports[service]}{path}"
        req = Request(url,body,{"Content-Type":"application/json"})
        with HTTP.open(req,timeout=4) as resp:
            return json.load(resp)

    def ready(self, s):
        data = wait(lambda:self.call(s,"/health"), s+" readiness")
        check(data["service"] == s and data["transport"] == self.mode, "Unexpected service or transport")

    def spawn(self, s):
        env = dict(os.environ, SERVICE=s, PORT=str(self.ports[s]), LAB_TESTING="1",
                   DATA_DIR=str(Path(self.tmp.name)/s),
                   LOCAL_TEST_JOURNAL=str(Path(self.tmp.name)/"transport.db"))
        with (self.folder/(s+".log")).open("ab") as log:
            self.children[s] = subprocess.Popen([sys.executable,"-u","-m","app.main"],
                                               cwd=ROOT,env=env,stdout=log,stderr=log)

    def start(self):
        if not self.local:
            ps = docker("compose","ps","-a")
            (self.folder/"containers.txt").write_text(ps,encoding="utf-8")
            for s in SERVICES:
                check(docker("compose","ps","-q",s), "Start the stack with docker compose up -d --build")
            topics = docker("compose","exec","-T","kafka","/opt/kafka/bin/kafka-topics.sh",
                            "--bootstrap-server","kafka:9092","--list")
            (self.folder/"topics.txt").write_text(topics,encoding="utf-8")
            for s in SERVICES:
                check("lab05."+s in topics.splitlines(), "Missing topic for "+s)
        for s in SERVICES:
            if self.local:
                self.ports[s] = free_port()
                self.spawn(s)
            self.ready(s)

    def kill(self,s):
        if self.local:
            proc = self.children[s]
            proc.kill()
            proc.wait(timeout=10)
            identity = str(proc.pid)
        else:
            identity = docker("compose","ps","-q",s)
            check(len(identity.splitlines()) == 1, "Expected exactly one container for "+s)
            docker("kill",identity)
        self.down[s] = identity
        if not self.local:
            check(docker("inspect","--format","{{.State.Running}}",identity) == "false","Still running")
        self.note("process killed" if self.local else "docker kill",service=s,identity=identity)

    def restore(self,s):
        if self.local:
            self.spawn(s)
        else:
            docker("start",self.down[s])
        del self.down[s]
        self.ready(s)
        self.note("restarted",service=s)

    def close(self):
        if self.local:
            for proc in self.children.values():
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=10)
            self.tmp.cleanup()
        else:
            for s in list(self.down):
                self.restore(s)

    def state(self,s,oid):
        return self.call(s,"/state/"+oid)

    def run(self,spec,prefix):
        case, held, point, killed, decline, qty = spec
        oid = prefix+"-"+case
        self.note("begin",order_id=oid,case=case)
        before = self.state(STOCK,oid)["available"]
        data = dict(order_id=oid,qty=qty,decline=decline)
        if held:
            self.call(held,"/test/barrier",dict(order_id=oid,point=point))
        created = self.call(ORDER,"/orders",data)
        check(created["status"] == "PENDING","Order was not created")
        if held:
            wait(lambda:self.call(held,"/health")["waiting"] == [oid,point],point)
            # A second SQLite connection sees only committed rows, even during a pause.
            during = {s:self.state(s,oid) for s in SERVICES}
            self.note("at barrier",order_id=oid,service=held,point=point,databases=during)
            if point == "Charge.before_commit":
                check(not during[PAY]["charges"], "Uncommitted charge visible")
            if point in ("Charge.after_commit","payment.succeeded.after_publish"):
                check(len(during[PAY]["charges"]) == 1 and not during[PAY]["outbox"][0]["sent_at"],
                      "Expected a committed charge and an unmarked outbox event")
            if point == "Release.before_commit":
                check(during[SAGA]["sagas"][0]["state"] == "COMPENSATING" and
                      during[ORDER]["orders"][0]["status"] == "PENDING", "Cancelled before release")
            if point == "Reserve.before_commit":
                check(not during[STOCK]["reservations"], "Reservation already committed")
            self.kill(killed)
            try:
                if held != killed:
                    self.call(held,"/test/barrier",{"resume":True})
                    def charge_sent():
                        return any(r["kind"]=="Charge" and r["sent_at"]
                                   for r in self.state(SAGA,oid)["outbox"])
                    wait(charge_sent,"Waiting for a durable Charge while payment is down")
                    pending = self.state(ORDER,oid)
                    check(pending["orders"][0]["status"]=="PENDING","Unavailable payment caused cancellation")
                    self.note("charge queued while payment is down", order_id=oid,
                              order=pending,saga=self.state(SAGA,oid),inventory=self.state(STOCK,oid))
                time.sleep(1)
            finally:
                self.restore(killed)
        final = wait(lambda: self.terminal(oid), "Order completion: "+oid)
        if point and point.endswith(".after_commit"):
            wait(lambda:any(r["state"]=="DUPLICATE" for r in self.state(held,oid)["history"]),
                 "Waiting for redelivery of an unacknowledged message")
        if case=="duplicate-payment-event":
            wait(lambda:any(r["state"]=="DUPLICATE" for r in self.state(SAGA,oid)["history"]),
                 "Duplicate payment event was not replayed")
        if case=="happy":
            check(self.call(ORDER,"/orders",data)==final,"Duplicate request changed order")
            try:
                self.call(ORDER,"/orders",dict(data,qty=qty+1))
            except HTTPError as e:
                check(e.code==409,"Expected HTTP 409")
            else:
                raise AssertionError("Conflicting order ID was accepted")
        def settled():
            states = {s:self.state(s,oid) for s in SERVICES}
            if all(row["sent_at"] for item in states.values() for row in item["outbox"]):
                return states
        states = wait(settled,"Outbox drain")
        after = states[STOCK]["available"]
        reason = "OUT_OF_STOCK" if case=="out-of-stock" else "PAYMENT_FAILED" if decline else None
        expected = "CANCELLED" if reason else "COMPLETED"
        reservation = "REJECTED" if reason=="OUT_OF_STOCK" else "RELEASED" if decline else "RESERVED"
        path = ["STARTED"]
        if reason!="OUT_OF_STOCK":
            path.append("RESERVED")
        if decline:
            path.append("COMPENSATING")
        path.append(expected)
        actual = [r["state"] for r in states[SAGA]["history"] if r["state"] not in ("DUPLICATE","IGNORED")]
        payments = states[PAY]["payments"]
        charges = states[PAY]["charges"]
        self.note("final SQL snapshot",order_id=oid,stock_before=before,databases=states)
        check(actual==path,"Wrong saga path "+str(actual))
        check((final["status"],final["reason"])==(expected,reason),"Wrong outcome")
        check(after==before-(0 if reason else qty),"Stock changed incorrectly")
        check(states[STOCK]["reservations"][0]["status"]==reservation,"Wrong reservation")
        check([c["amount"] for c in charges]==([] if reason else [qty*PRICE]),"Wrong charges")
        check([p["status"] for p in payments]==([] if reason=="OUT_OF_STOCK" else
              ["FAILED" if decline else "SUCCEEDED"]),"Payment mismatch")
        actions = [r["kind"] for r in states[SAGA]["outbox"]]
        check(actions.count("Release")==int(decline) and actions.count("Complete")+actions.count("Cancel")==1,
              "Incorrect number of compensation or terminal commands")
        return dict(case=case,order_id=oid,status=expected,reason=reason,states=actual,
                    stock_before=before,stock_after=after,reservation=reservation,charges=len(charges),
                    released=actions.count("Release"),amount_charged=sum(c["amount"] for c in charges))

    def terminal(self,oid):
        order = self.call(ORDER,"/orders/"+oid)
        return order if order["status"] in ("COMPLETED","CANCELLED") else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local",action="store_true",help="Disposable offline journal instead of Kafka")
    parser.add_argument("--case",choices=[s[0] for s in CASES],help="Run just one scenario")
    args = parser.parse_args()
    prefix = uuid.uuid4().hex[:10]
    folder = ROOT/"evidence"/(("local-" if args.local else "kafka-")+prefix)
    folder.mkdir(parents=True)
    lab = Lab(args.local,folder)
    report = dict(transport=lab.mode,started=now(),results=[],complete=False)
    print("Transport:",lab.mode," Evidence:",folder,flush=True)
    try:
        lab.start()
        for spec in CASES:
            if args.case and spec[0]!=args.case:
                continue
            print("Testing",spec[0],flush=True)
            row = lab.run(spec,prefix)
            report["results"].append(row)
            print("PASS",row["order_id"],row["status"],row["reason"] or "",
                  "charges",row["charges"],"stock",row["stock_before"],"->",row["stock_after"],flush=True)
        if not args.local:
            groups = docker("compose","exec","-T","kafka","/opt/kafka/bin/kafka-consumer-groups.sh",
                            "--bootstrap-server","kafka:9092","--all-groups","--describe")
            (folder/"offsets.txt").write_text(groups,encoding="utf-8")
            logs = docker("compose","logs","--no-color","--tail","160",*SERVICES)
            (folder/"services.log").write_text(logs,encoding="utf-8")
        report["complete"] = True
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        report["finished"] = now()
        (folder/"summary.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        try:
            lab.close()
        finally:
            archive = shutil.make_archive(str(folder), "zip", root_dir=folder)
            print("Evidence ZIP:",archive,flush=True)
    print("PASSED",len(report["results"]),"scenarios using",lab.mode,flush=True)


if __name__=="__main__":
    main()

