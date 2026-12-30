"""Reconcile local events and ADIF against an operator's own event log."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
from uuid import NAMESPACE_URL, uuid5

from radio import band_for, mode_for


def parse_adif(raw, station, owner):
    if len(raw) > 20 * 1024 * 1024:
        raise ValueError("El archivo supera 20 MB.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    tag = re.compile(r"<([a-z0-9_]+)(?::([0-9]{1,8})(?::[^>]*)?)?\s*>", re.I)
    fields, rows, skipped, pos = {}, {}, 0, 0
    while match := tag.search(text, pos):
        name, size = match.groups()
        name = name.upper()
        pos = match.end()
        if size:
            end = pos + int(size)
            if end > len(text):
                raise ValueError("Campo ADIF incompleto.")
            fields[name] = text[pos:end].strip()
            pos = end
        elif name == "EOH":
            fields.clear()
        elif name == "EOR":
            record, fields = fields, {}
            try:
                if record.get("STATION_CALLSIGN", "").upper() != station:
                    raise ValueError
                date, time = record["QSO_DATE"], record["TIME_ON"]
                if not re.fullmatch(r"[0-9]{8}", date) or not re.fullmatch(r"[0-9]{4}([0-9]{2})?", time):
                    raise ValueError
                utc = datetime.strptime(date + time.ljust(6, "0"), "%Y%m%d%H%M%S").isoformat()
                call = record["CALL"].upper()
                mode = mode_for(record.get("SUBMODE") or record.get("MODE", ""))
                freq = record.get("FREQ", "")
                band = record.get("BAND", "").lower()
                if freq:
                    if not re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,6})?", freq):
                        raise ValueError
                    inferred = band_for(int(Decimal(freq)*1000000))
                    if band and band != inferred:
                        raise ValueError
                    band = inferred
                if not band or not mode or not re.fullmatch(r"[A-Z0-9/-]{1,20}", call):
                    raise ValueError
                key = str(uuid5(NAMESPACE_URL, f"adif/{owner}/{station}/{utc}/{call}/{band}/{mode}"))
                if key in rows:
                    raise ValueError
                rows[key] = dict(event_id=key, station=station, utc=utc, call=call, mode=mode,
                                 band=band, frequency=freq, rst_sent=record.get("RST_SENT", ""),
                                 rst_rcvd=record.get("RST_RCVD", ""), origin="ADIF", reservation=None, coarse=len(time)==4)
            except (KeyError, ValueError, InvalidOperation):
                skipped += 1
    return list(rows.values()), skipped + int(bool(fields))


def identity(row):
    return tuple(row[k] for k in ("utc", "call", "band", "mode"))


def details(row):
    return identity(row) + (Decimal(row["frequency"] or "0"), row["rst_sent"], row["rst_rcvd"])


def compare(ledger, local, imported=()):
    """Yield (status, proposed fields, remote snapshot, original local record)."""
    by_key = {r["live"]: r for r in ledger["rows"] if r["live"]}
    by_contact = {identity(r): r for r in ledger["rows"]}
    by_minute = {(r["utc"][:16], r["call"], r["band"], r["mode"]): r for r in ledger["rows"]}
    removed = set(ledger["removed"])
    seen, keys = set(), set()
    originals = {row["event_id"]: (state, row) for state, row in local}
    entries = [(state, row, (state, row)) for state, row in local]
    entries.extend(("import", row, None) for row in imported if row["event_id"] not in originals)
    for state, original, before in entries:
        if original["station"] != ledger["station"]:
            continue
        row = dict(original)
        if state == "import" and identity(row) in keys:
            continue
        keys.add(identity(row))
        slots = [s for s in ledger["reservations"] if
                 (s["id"] == row["reservation"] if row["reservation"] else
                  (s["band"], s["mode"]) == (row["band"], row["mode"]) and
                  s["start"] <= row["utc"] and (not s["end"] or row["utc"] < s["end"]))]
        slot = slots[0] if len(slots) == 1 else None
        live = None
        if slot:
            row["reservation"] = slot["id"]
            batch = uuid5(NAMESPACE_URL, "quendasync/{}/{}/{}".format(
                ledger["owner"], ledger["award"], slot["id"]))
            live = str(uuid5(batch, row["event_id"]))
        linked = by_key.get(live)
        remote = linked or by_contact.get(identity(row))
        if not remote and row.get("coarse"):
            remote = by_minute.get((row["utc"][:16], row["call"], row["band"], row["mode"]))
        if remote:
            seen.add(remote["version"])
        if live in removed:
            status = "deleted"
        elif linked and state == "contactdelete":
            status = "delete"
        elif remote:
            if details(row) == details(remote):
                status = "same"
            elif linked and state != "resolved":
                status = "edit"
            else:
                status = "different"
        elif state in ("contactdelete", "resolved", "deleted"):
            status = "absent"
        elif not slot or (slot["band"], slot["mode"]) != (row["band"], row["mode"]) or not (
                slot["start"] <= row["utc"] and (not slot["end"] or row["utc"] < slot["end"])):
            status = "outside"
        else:
            status = "missing"
        yield status, row, remote, before
    for remote in ledger["rows"]:
        if remote["version"] not in seen:
            yield "remote", remote, remote, None
