"""Focused tests of guards, transactional boundaries and replay."""
import sqlite3
import unittest
from app import model as m


class Tests(unittest.TestCase):
    def setUp(self):
        self.order = {"order_id":"example","qty":2,"amount":2500,"decline":False}
        self.db = {}
        for role in m.SERVICES:
            db = m.connect(":memory:")
            self.addCleanup(db.close)
            m.initialize(db,role)
            self.db[role] = db

    def send(self, kind, suffix="", pause=lambda *_:None):
        msg = {"id":"example:"+kind+suffix,"order":self.order,"kind":kind}
        m.handle(self.db[m.DEST[kind]],m.DEST[kind],msg,pause)

    def state(self, role):
        return m.snapshot(self.db[role],role,"example")

    def test_terminal_success_ignores_late_failure(self):
        for kind in ("order.created","inventory.reserved","payment.succeeded","payment.failed","inventory.released"):
            self.send(kind)
        result = self.state(m.SAGA)
        self.assertEqual(result["sagas"][0]["state"],"COMPLETED")
        self.assertEqual([x["kind"] for x in result["outbox"]],["Reserve","Charge","Complete"])

    def test_compensation_once_and_terminal_guard(self):
        for kind in ("order.created","inventory.reserved","payment.failed"):
            self.send(kind)
        self.assertEqual(self.state(m.SAGA)["sagas"][0]["state"],"COMPENSATING")
        self.send("payment.failed")
        self.send("payment.failed","-new-id")
        self.send("payment.succeeded")
        self.assertEqual([x["kind"] for x in self.state(m.SAGA)["outbox"]],["Reserve","Charge","Release"])
        self.send("inventory.released")
        self.send("payment.succeeded","-late")
        result = self.state(m.SAGA)
        self.assertEqual(result["sagas"][0]["state"],"CANCELLED")
        self.assertEqual([x["kind"] for x in result["outbox"]],["Reserve","Charge","Release","Cancel"])

    def test_inventory_and_payment_idempotency(self):
        for kind in ("Reserve","Charge","Release"):
            for extra in ("","","-new-id"):
                self.send(kind,extra)
        self.assertEqual(len(self.state(m.PAY)["charges"]),1)
        self.assertEqual(self.state(m.STOCK)["available"],m.INITIAL)
        self.assertEqual(len(self.state(m.STOCK)["outbox"]),2)

    def test_failed_write_rolls_back_inbox_outbox_and_charge(self):
        def fail(*_):
            raise sqlite3.OperationalError("abort")
        with self.assertRaises(sqlite3.OperationalError):
            self.send("Charge",pause=fail)
        for key in ("payments","charges","outbox","inbox"):
            self.assertEqual(self.state(m.PAY)[key],[])
        self.send("Charge")
        self.assertEqual(len(self.state(m.PAY)["charges"]),1)

    def test_order_input_and_duplicate(self):
        for invalid in (True,0,-1,"1",1.3,1000001):
            with self.assertRaises(ValueError):
                m.create(self.db[m.ORDER],{"order_id":"example","qty":invalid})
        for fresh in (True, False):
            self.assertEqual(m.create(self.db[m.ORDER],{"order_id":"example","qty":2})[1],fresh)
        with self.assertRaises(FileExistsError):
            m.create(self.db[m.ORDER],{"order_id":"example","qty":3})
        self.assertEqual(len(self.state(m.ORDER)["outbox"]),1)

    def test_not_enough_stock_for_two_orders(self):
        self.order["qty"] = m.INITIAL
        self.send("Reserve")
        other = dict(self.order,order_id="other",qty=1)
        m.handle(self.db[m.STOCK],m.STOCK,dict(id="other:Reserve",kind="Reserve",order=other),lambda *_:None)
        state = m.snapshot(self.db[m.STOCK],m.STOCK,"other")
        self.assertEqual(state["available"],0)
        self.assertEqual(state["reservations"][0]["status"],"REJECTED")

    def test_out_of_order_signal(self):
        self.send("order.created")
        self.send("payment.succeeded","-premature")
        self.assertEqual(self.state(m.SAGA)["sagas"][0]["state"],"STARTED")
        self.send("inventory.rejected")
        self.send("inventory.reserved","-late")
        self.assertEqual(self.state(m.SAGA)["sagas"][0]["reason"],"OUT_OF_STOCK")
        self.assertEqual([x["kind"] for x in self.state(m.SAGA)["outbox"]],["Reserve","Cancel"])


if __name__=="__main__":
    unittest.main()

