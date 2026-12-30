from uuid import NAMESPACE_URL, uuid5
import unittest

from n1mm import parse
from outbox import Outbox
from recovery import compare, parse_adif
from test_n1mm import packet


def adif(station="EG1TEST", utc="124500"):
    return (f"<STATION_CALLSIGN:{len(station)}>{station}<QSO_DATE:8>20261230"
            f"<TIME_ON:{len(utc)}>{utc}<CALL:6>EA2ABC<FREQ:8>14.25012"
            "<MODE:3>USB<RST_SENT:2>59<RST_RCVD:2>57<EOR>")


class Reconciliation(unittest.TestCase):
    def setUp(self):
        self.box = Outbox(":memory:")
        self.addCleanup(self.box.db.close)
        self.slot = dict(id=45, reservation=45, callsign="EG1TEST", band="20m", mode="SSB",
                         start="2026-12-30T12:30:00", end="2026-12-30T13:00:00")
        self.profile = dict(operator_id=7, reservations=[self.slot])
        self.ledger = dict(owner=7, award=9, station="EG1TEST", reservations=[self.slot],
                           rows=[], removed=[], locked=False)

    def test_import_only_matching_station(self):
        data = (adif()+adif("EA1RFI")+adif()+adif(utc="130000")).encode()
        rows, skipped = parse_adif(data, "EG1TEST", 7)
        self.assertEqual(skipped, 2)
        first, second = compare(self.ledger, [], rows)
        self.assertEqual(first[0], "missing")
        self.assertEqual(first[1]["reservation"], 45)
        self.assertEqual(second[0], "outside")
        self.assertTrue(self.box.reconcile(7, None, "pending", first[1]))
        self.assertFalse(self.box.reconcile(7, None, "pending", first[1]))
        self.assertEqual(self.box.next(7)["mode"], "SSB")

    def test_n1mm_pair_after_release_and_race(self):
        self.box.record(parse(packet()), self.profile)
        original = self.box.next(7)
        self.box.finish(original, "sent")
        batch = uuid5(NAMESPACE_URL, "quendasync/7/9/45")
        key = str(uuid5(batch, original["event_id"]))
        self.ledger["rows"] = [dict(original, version="v1", live=key)]
        self.profile["reservations"] = []
        self.box.record(parse(packet("contactdelete")), self.profile)
        old = self.box.rows(7)[0]
        self.assertEqual(next(compare(self.ledger, [old]))[0], "delete")
        self.box.record(parse(packet("contactreplace", "EA2XYZ")), self.profile)
        self.assertFalse(self.box.reconcile(7, old, "resolved", old[1]))
        status, body, remote, _ = next(compare(self.ledger, self.box.rows(7)))
        self.assertEqual((status, body["reservation"], body["call"]), ("edit", 45, "EA2XYZ"))
        self.assertEqual(remote["call"], "EA2ABC")

    def test_minute_precision_and_no_automatic_removal(self):
        rows, _ = parse_adif(adif(utc="1245").encode(), "EG1TEST", 7)
        self.ledger["rows"] = [dict(rows[0], utc="2026-12-30T12:45:59", version="a", live="")]
        self.assertEqual(next(compare(self.ledger, [], rows))[0], "different")
        self.assertEqual(next(compare(self.ledger, []))[0], "remote")

    def test_ambiguous_reservation(self):
        self.ledger["reservations"].append(dict(self.slot, id=46))
        rows, _ = parse_adif(adif().encode(), "EG1TEST", 7)
        self.assertEqual(next(compare(self.ledger, [], rows))[0], "outside")
