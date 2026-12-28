"""Pay completed individual activities through the same ledger used at checkout."""

import logging
import sqlite3
from contextlib import closing
from math import ceil
from threading import Thread
from time import monotonic, sleep
from uuid import UUID

LOG = logging.getLogger(__name__)


class ActivityIncome:
    """Activity changes run under the game lock. Only the payout worker contacts Payment."""

    def __init__(self, game, rules, database, clock=monotonic):
        self.game = game
        self.rules = rules
        self.database = database
        self.clock = clock
        self.active = {}
        self.messages = {}
        with closing(sqlite3.connect(database)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS wages (
                transfer TEXT PRIMARY KEY, resident TEXT NOT NULL, wallet TEXT NOT NULL,
                action TEXT NOT NULL, amount INTEGER NOT NULL, status TEXT NOT NULL,
                retry_at INTEGER DEFAULT 0,
                earned_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            for uid, amount, status in db.execute("SELECT resident, amount, status FROM wages ORDER BY rowid"):
                self._notify(uid, amount, status)

    def identity(self, player):
        return next((uid for uid, obj in self.game.players.items() if obj is player), None)

    def eligible(self, player, action):
        uid = self.identity(player)
        return (action in self.rules and uid in self.game.wallets
                and "address" in self.game.profiles[uid])

    def begin(self, activity):
        action = activity.action_for(activity.leader)
        if self.eligible(activity.leader, action):
            deadline = self.clock() + self.rules[action]["seconds"]
            self.active[activity.id] = (activity, action, deadline)

    def finish(self, activity):
        if activity.id not in self.active:
            return
        _, action, deadline = self.active[activity.id]
        uid = self.identity(activity.leader)
        if self.clock() >= deadline:
            amount = self.rules[action]["amount_minor"]
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("""INSERT INTO wages (transfer, resident, wallet, action, amount, status)
                              VALUES (?, ?, ?, ?, ?, 'queued')""",
                           (str(UUID(activity.id)), uid, self.game.wallets[uid], action, amount))
            self._notify(uid, amount, "queued")
        else:
            self.messages[uid] = "本次工作提前结束，未产生工资。"
        del self.active[activity.id]

    def advance(self):
        for activity, _, deadline in list(self.active.values()):
            if self.clock() >= deadline:
                self.game.world.activities.leave(activity.leader)

    def _notify(self, uid, amount, status):
        label = {"completed": "已到账", "failed": "发放失败，请核对支付记录"}.get(status, "待到账")
        self.messages[uid] = f"工资 {amount / 100:.2f} USD {label}。"

    def status(self, player):
        session = player.state.session
        if session and session.id in self.active:
            _, action, deadline = self.active[session.id]
            remaining = max(0, ceil(deadline - self.clock()))
            return f"还需 {remaining} 秒，完成后自动结束并发放 {self.rules[action]['amount_minor'] / 100:.2f} USD。"
        return self.messages.get(self.identity(player), "")

    def pay_pending(self, pay):
        with closing(sqlite3.connect(self.database)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT * FROM wages WHERE status IN ('queued', 'checking')
                                 AND retry_at <= strftime('%s','now') ORDER BY rowid""").fetchall()
            for row in rows:
                key = row["transfer"]
                # Persist the ID before sending. A lost response must be reconciled by this ID.
                with db:
                    db.execute("UPDATE wages SET status='checking' WHERE transfer=?", (key,))
                try:
                    status = pay(row)
                except (OSError, ValueError, RuntimeError, KeyError) as error:
                    LOG.warning("Wage %s awaiting reconciliation (%s)", key, type(error).__name__)
                    status = "unknown"
                if status not in ("completed", "failed"):
                    with db:
                        db.execute("UPDATE wages SET retry_at=strftime('%s','now')+30 WHERE transfer=?", (key,))
                    continue
                with db:
                    db.execute("UPDATE wages SET status=? WHERE transfer=?", (status, key))
                with self.game.lock:
                    self._notify(row["resident"], row["amount"], status)
                LOG.info("Wage %s %s", key, status)

    def start(self, pay):
        def run():
            while True:
                try:
                    with self.game.lock:
                        self.advance()
                    self.pay_pending(pay)
                except Exception:
                    LOG.exception("Activity income worker failed")
                sleep(1)

        Thread(target=run, name="activity-income", daemon=True).start()


def transfer_wage(employer, row):
    # Use PaymentBundle's client both in the repository and in the standalone world image.
    if __package__:
        from emuvista.bundles.PaymentBundle.tools.skills.payment.scripts import (
            client,
            payment,
        )
    else:
        from wage_client import client, payment

    session = client.authenticate(employer, employer["email"], employer["password"])
    items, headers = client.wallets(employer, session)
    payer = client.select_wallet(items, group="SEED", currency="USD")
    if payer["account"] != employer["account"] or payer["scale"] != 2:
        raise ValueError("Unexpected payroll wallet")
    target = {"account": row["wallet"], "group": payer["group"]}
    intent = {"id": row["transfer"], "account": payer["account"], "target": target,
              "amountMinor": row["amount"], "description": "Activity wages: " + row["action"]}
    if row["status"] == "checking":
        try:
            receipt = client.payment_request(payer["accountingURL"] + "/transfers/" + intent["id"], headers=headers)
        except client.HTTPError as error:
            if error.response.status_code != 404:
                raise
        else:
            return payment.payment_status(payment.verified_payment(intent, receipt))
    try:
        receipt = payment.submit_transfer(intent, payer, headers, target)
    except client.HTTPError as error:
        if error.response.status_code in (400, 403, 422):
            return "failed"
        raise
    return payment.payment_status(payment.verified_payment(intent, receipt))
