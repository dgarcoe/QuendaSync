"""Local N1MM Logger+ contact stream. No network writes."""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
import re
import socket
from radio import Radio, digital, mode_for, telemetry
from xml.etree import ElementTree as ET

BANDS = dict(zip("1.8 3.5 5 7 10 14 18 21 24 28 40 50 144 420 432".split(),
                 "160m 80m 60m 40m 30m 20m 17m 15m 12m 10m 8m 6m 2m 70cm 70cm".split()))
EVENTS = {"contactinfo": "Nuevo", "contactreplace": "Editado", "contactdelete": "Borrado"}


@dataclass(frozen=True)
class Contact:
    key: tuple
    event: str
    time: datetime
    station: str
    call: str
    band: str
    mode: str
    tx_hz: int
    sent: str
    received: str
    origin: str = "N1MM+"

    def summary(self):
        radio = f"{self.tx_hz / 1000:.2f} kHz" if self.tx_hz else ""
        return (f"{self.time:%H:%M:%S}  {EVENTS[self.event]}  {self.call}\n"
                f"{self.station} · {self.band} {self.mode}  {radio}").strip()


def parse(packet):
    if packet.startswith(bytes.fromhex("adbccbda")):
        return digital(packet, Contact)
    if len(packet) > 32768 or b"\x00" in packet or b"<!DOCTYPE" in packet:
        return None
    try:
        root = ET.fromstring(packet.decode("utf-8-sig"))
        if root.tag not in EVENTS and root.tag.lower() != "radioinfo":
            return None
        fields = {child.tag.lower(): (child.text or "").strip() for child in root}
        if fields.get("app", "").upper() != "N1MM":
            return None
        if root.tag.lower() == "radioinfo":
            return telemetry(fields)
        station, call = fields["mycall"].upper(), fields["call"].upper()
        if not all(re.fullmatch(r"[A-Z0-9/-]{1,24}", s) for s in (station, call)):
            return None
        utc = datetime.strptime(fields["timestamp"], "%Y-%m-%d %H:%M:%S")
        key = (fields.get("contestnr"), fields.get("id") or (station, call, utc))
        band = BANDS.get(fields["band"], fields["band"][:8] + " MHz")
        mode = mode_for(fields.get("mode", ""))
        hz = int(fields.get("txfreq") or 0) * 10
        if not 0 <= hz <= 10**12 or (root.tag != "contactdelete" and
                                    not re.fullmatch("[A-Z0-9-]{1,12}", mode)):
            return None
        return Contact(key, root.tag, utc, station, call, band, mode, hz,
                       fields.get("snt", ""), fields.get("rcv", ""))
    except (ValueError, KeyError, ET.ParseError):
        return None


class Receiver:
    def __init__(self, port=12060):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.recent = OrderedDict()
        self.radio = None
        try:
            self.sock.bind(("127.0.0.1", port))
            self.sock.setblocking(False)
        except OSError:
            self.close()
            raise

    def close(self):
        self.sock.close()

    def read(self, receive=None):
        changed = False
        for _ in range(64):
            try:
                packet = self.sock.recv(65535)
            except BlockingIOError:
                break
            contact = parse(packet)
            if isinstance(contact, Radio):
                self.radio = contact
                continue
            if contact is None or self.recent.get(contact.key) == contact:
                continue
            if receive:
                receive(contact)
            self.recent[contact.key] = contact
            self.recent.move_to_end(contact.key, last=False)
            if len(self.recent) > 50:
                self.recent.popitem()
            changed = True
        return changed
