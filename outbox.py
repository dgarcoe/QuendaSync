"""One durable record per operator and N1MM event. Never persist OAuth credentials."""
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
from uuid import NAMESPACE_URL, uuid5

import requests


class Outbox:
    def __init__(self, path=None):
        if path is None:
            folder = Path.home() / ".quendasync"
            folder.mkdir(mode=0o700, exist_ok=True)
            path = folder / "contacts.sqlite3"
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS contacts (
            event TEXT PRIMARY KEY, owner INTEGER, body TEXT, state TEXT)""")

    def record(self, row, profile):
        owner = profile["operator_id"]
        key = str(uuid5(NAMESPACE_URL, json.dumps([owner, row.key], default=str)))
        slots = [slot for slot in profile["reservations"]
                 if (slot["callsign"].upper(), slot["band"], slot["mode"])
                 == (row.station, row.band, row.mode)]
        body = dict(event_id=key, station=row.station, call=row.call,
                    band=row.band, mode=row.mode, utc=row.time.isoformat(),
                    rst_sent=row.sent, rst_rcvd=row.received,
                    frequency=str(Decimal(row.tx_hz) / 1000000) if row.tx_hz else "",
                    reservation=slots[0]["reservation"] if len(slots) == 1 else None)
        state = "pending" if body["reservation"] else "reservation"
        if row.event != "contactinfo":
            state = row.event
        with self.db:
            encoded = json.dumps(body)
            self.db.execute("INSERT OR IGNORE INTO contacts VALUES(?,?,?,?)",
                            (key, owner, encoded, state))
            if row.event != "contactinfo":
                self.db.execute("UPDATE contacts SET body=?,state=? WHERE event=?",
                                (encoded, state, key))
            else:
                self.db.execute("""UPDATE contacts SET state='conflict'
                    WHERE event=? AND body<>? AND state='pending'""", (key, encoded))

    def next(self, owner):
        row = self.db.execute("""SELECT body FROM contacts WHERE owner=? AND state='pending'
                               ORDER BY rowid LIMIT 1""", (owner,)).fetchone()
        return json.loads(row[0]) if row else None

    def finish(self, body, state):
        with self.db:
            self.db.execute("""UPDATE contacts SET state=? WHERE event=? AND state='pending'""",
                            (state, body["event_id"]))

    def status(self, owner):
        counts = dict(self.db.execute(
            "SELECT state,count(*) FROM contacts WHERE owner=? GROUP BY state", (owner,)))
        sent = counts.pop("sent", 0)
        pending = counts.pop("pending", 0)
        return f"Enviados {sent} · Pendientes {pending} · Revisar {sum(counts.values())}"

    def review(self, owner):
        for state, body in self.db.execute(
                "SELECT state,body FROM contacts WHERE owner=? AND state NOT IN ('sent','pending') ORDER BY rowid DESC",
                (owner,)):
            yield state, json.loads(body)


def deliver(url, token, body):
    try:
        response = requests.post(url, data=body, timeout=10, allow_redirects=False,
                                 headers={"Authorization": "Bearer " + token})
        if response.status_code in (200, 201):
            ack = response.json()
            if ack.get("saved") is True and ack.get("event_id") == body["event_id"]:
                return "sent"
        if response.status_code in (400, 409):
            code = response.json().get("error")
            if code in ("duplicate", "stale", "conflict", "frequency", "invalid", "reservation"):
                return code
    except (requests.RequestException, ValueError, AttributeError):
        pass
    return "retry"
