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

        self.db.execute("CREATE INDEX IF NOT EXISTS by_owner ON contacts(owner,state)")
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT)")

    def udp_port(self):
        row = self.db.execute("SELECT value FROM settings WHERE name='port'").fetchone()
        return row[0] if row else "12060"

    def save_port(self, port):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES('port',?)", (str(port),))

    def record(self, row, profile):
        owner = profile["operator_id"]
        key = str(uuid5(NAMESPACE_URL, json.dumps([owner, row.key], default=str)))
        slots = [slot for slot in profile["reservations"]
                 if (slot["callsign"].upper(), slot["band"], slot["mode"])
                 == (row.station, row.band, row.mode)]
        body = dict(event_id=key, origin=row.origin, station=row.station, call=row.call,
                    band=row.band, mode=row.mode, utc=row.time.isoformat(),
                    rst_sent=row.sent, rst_rcvd=row.received,
                    frequency=str(Decimal(row.tx_hz) / 1000000) if row.tx_hz else "",
                    reservation=slots[0]["reservation"] if len(slots) == 1 else None)
        state = "pending" if body["reservation"] else "reservation"
        if not slots and row.event == "contactinfo":
            active = profile["reservations"]
            same = [s for s in active if s["callsign"].upper() == row.station]
            if not active:
                body["reason"] = "none"
            elif not same:
                body["reason"] = "station"
            elif not any(s["band"] == row.band for s in same):
                body["reason"] = "band"
            else:
                body["reason"] = "mode"
            body["expected"] = ", ".join(
                "{callsign} {band} {mode}".format(**s) for s in (same or active))
        if row.event != "contactinfo":
            state = row.event
        with self.db:
            previous = self.db.execute("SELECT body FROM contacts WHERE event=? AND owner=?",
                                       (key, owner)).fetchone()
            if previous and row.event != "contactinfo":
                original = json.loads(previous[0])
                body["reservation"] = original["reservation"]
                if row.event == "contactdelete":
                    body = original
                elif original["station"] != row.station:
                    state = "conflict"
            encoded = json.dumps(body)
            self.db.execute("INSERT OR IGNORE INTO contacts VALUES(?,?,?,?)",
                            (key, owner, encoded, state))
            if row.event != "contactinfo":
                self.db.execute("UPDATE contacts SET body=?,state=? WHERE event=?",
                                (encoded, state, key))
            else:
                self.db.execute("""UPDATE contacts SET state='conflict'
                    WHERE event=? AND body<>? AND state='pending'""", (key, encoded))

    def next(self, owner, priority=None):
        if priority:
            selected = self.db.execute(
                "SELECT body FROM contacts WHERE owner=? AND event=? AND state='pending'",
                (owner, priority)).fetchone()
            if selected:
                return json.loads(selected[0])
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
        counts.pop("resolved", None)
        sent = counts.pop("sent", 0)
        pending = counts.pop("pending", 0)
        return f"Enviados {sent} · Pendientes {pending} · Revisar {sum(counts.values())}"

    def rows(self, owner, group="Todos", limit=150, offset=0):
        clause = {
            "Todos": "1", "Pendientes": "state='pending'", "Enviados": "state='sent'",
            "Revisar": "state NOT IN ('sent','pending','resolved')",
            "Resueltos": "state='resolved'",
        }[group]
        cursor = self.db.execute(
            f"SELECT state,body FROM contacts WHERE owner=? AND {clause} ORDER BY rowid DESC LIMIT ? OFFSET ?",
            (owner, limit, offset))
        return [(state, json.loads(body)) for state, body in cursor]

    def change(self, owner, body, original, action):
        if original in ("sent", "resolved", "pending"):
            return False
        if action == "pending":
            if original not in ("disabled", "reservation", "stale", "frequency", "invalid") or not body["reservation"]:
                return False
        elif action != "resolved":
            return False
        with self.db:
            return self.db.execute(
                "UPDATE contacts SET state=? WHERE owner=? AND event=? AND state=? AND body=?",
                (action, owner, body["event_id"], original, json.dumps(body))).rowcount == 1

    def reconcile(self, owner, before, state, body):
        """Refuse to overwrite a newer UDP event while the comparison is open."""
        key = body["event_id"]
        with self.db:
            if before is None:
                return self.db.execute("INSERT OR IGNORE INTO contacts VALUES(?,?,?,?)",
                                       (key, owner, json.dumps(body), state)).rowcount == 1
            old_state, old_body = before
            return self.db.execute(
                "UPDATE contacts SET body=?,state=? WHERE event=? AND owner=? AND state=? AND body=?",
                (json.dumps(body), state, key, owner, old_state, json.dumps(old_body))).rowcount == 1

    def export(self, owner):
        lines = []
        for state, row in self.rows(owner, "Pendientes", -1):
            date, utc = row["utc"].split("T")
            fields = dict(CALL=row["call"], STATION_CALLSIGN=row["station"],
                          QSO_DATE=date.replace("-", ""), TIME_ON=utc.replace(":", ""),
                          BAND=row["band"], MODE=row["mode"], FREQ=row["frequency"],
                          RST_SENT=row["rst_sent"], RST_RCVD=row["rst_rcvd"])
            lines.append("".join(f"<{k}:{len(v)}>{v}" for k, v in fields.items() if v) + "<EOR>\n")
        return "".join(lines)

    def review(self, owner):
        for state, body in self.db.execute(
                "SELECT state,body FROM contacts WHERE owner=? AND state NOT IN ('sent','pending','resolved') ORDER BY rowid DESC",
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
            if code in ("duplicate", "stale", "conflict", "frequency", "invalid", "reservation", "disabled", "deleted"):
                return code
    except (requests.RequestException, ValueError, AttributeError):
        pass
    return "retry"
