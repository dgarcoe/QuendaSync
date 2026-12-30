from datetime import datetime
import socket
import struct
import unittest

from n1mm import parse, Receiver
from outbox import Outbox


def logged(app="WSJT-X", mode="FT8", version=3, station="EG40RKV", kind=5):
    def text(s):
        return struct.pack(">I", len(s)) + s.encode("ascii")

    header = struct.pack(">III", 0xadbccbda, version, kind) + text(app)
    end = struct.pack(">qIB", 2440588 + 20000, 64000, 1)
    start = struct.pack(">qIB", 2440588 + 20000, 12345, 1)
    return (header + end + text("EA1RFI") + text("IN52") + struct.pack(">Q", 28074000)
            + text(mode) + text("-09") + text("+03") + text("") + text("") + text("")
            + start + text("EA2TEST") + text(station) + text("IN52"))


PROFILE = dict(operator_id=7, reservations=[
    dict(reservation=48, callsign="EG40RKV", band="10m", mode="FT8")])
RADIO = (b"<RadioInfo><app>N1MM</app><RadioNr>1</RadioNr><ActiveRadioNr>1</ActiveRadioNr>"
         b"<Freq>1420000</Freq><TXFreq>2830000</TXFreq><Mode>USB</Mode></RadioInfo>")


class RadioTests(unittest.TestCase):
    def test_split_and_warning(self):
        radio = parse(RADIO)
        self.assertEqual((radio.hz, radio.mode), (28300000, "SSB"))
        self.assertIn("Modo sin reservar", radio.banner(PROFILE)[0])
        self.assertIn("Banda sin reservar", parse(RADIO.replace(b"2830000", b"1425000")).banner(PROFILE)[0])
        self.assertIn("coinciden", radio.banner(dict(reservations=[dict(band="10m", mode="SSB")]))[0])
        self.assertIsNone(parse(RADIO.replace(b"Nr>1</Active", b"Nr>2</Active")))

    def test_logged_formats(self):
        for args in (("WSJT-X", "FT8", 3), ("JTDX", "FT4", 2)):
            row = parse(logged(*args))
            self.assertEqual(row.origin, args[0])
            self.assertEqual(row.time, datetime(2024, 10, 4, 0, 0, 12))
            self.assertEqual((row.call, row.station, row.band, row.mode),
                             ("EA1RFI", "EG40RKV", "10m", args[1]))
            self.assertEqual((row.sent, row.received), ("-09", "+03"))

    def test_ignore_unconfirmed_and_malformed(self):
        for data in (logged(kind=2), logged(kind=12), logged(station=""),
                     logged(version=1), logged()[:47], logged(mode="JT65")):
            self.assertIsNone(parse(data))

    def test_udp_delivery(self):
        box = Outbox(":memory:")
        self.addCleanup(box.db.close)
        listener = Receiver(0)
        self.addCleanup(listener.close)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            for data in (RADIO, logged(), logged(), logged(kind=12)):
                sender.sendto(data, listener.sock.getsockname())
            listener.read(lambda row: box.record(row, PROFILE))
        self.assertIsNotNone(listener.radio)
        self.assertEqual(len(box.rows(7)), 1)
        self.assertEqual(box.next(7)["reservation"], 48)

    def test_review_snapshot(self):
        box = Outbox(":memory:")
        self.addCleanup(box.db.close)
        box.record(parse(logged(station="EA2TEST")), PROFILE)
        self.assertIsNone(box.next(7))
        body = box.rows(7)[0][1]
        self.assertEqual(body["reason"], "station")
        self.assertEqual(body["expected"], "EG40RKV 10m FT8")


class PresenceTests(unittest.TestCase):
    def test_share_only_unique_matches(self):
        from radio import station_updates
        tx = parse(RADIO)
        slots = [dict(reservation=1, band="10m", mode="SSB")]
        profile = dict(reservations=slots)
        self.assertEqual(station_updates(profile, tx, False), ((1, "SSB", 0),))
        self.assertEqual(station_updates(profile, tx, True), ((1, "SSB", 28300000),))
        self.assertEqual(station_updates(PROFILE, tx, True)[0][2], 0)
        slots.append(dict(reservation=2, band="10m", mode="SSB"))
        self.assertFalse(any(row[2] for row in station_updates(profile, tx, True)))

    def test_stale(self):
        from radio import Radio, station_updates
        from time import monotonic
        self.assertEqual(station_updates(PROFILE, Radio(28074000, "FT8", monotonic()-31), True)[0][2], 0)
