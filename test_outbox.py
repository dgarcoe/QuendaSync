from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import requests

from n1mm import parse
from test_n1mm import packet
from outbox import Outbox, deliver


class QueueTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / "queue.sqlite"
        self.box = Outbox(self.path)
        self.addCleanup(lambda: self.box.db.close())
        self.profile = {"operator_id": 7, "reservations": [
            dict(reservation=12, callsign="EG1TEST", band="20m", mode="SSB")]}
        self.row = parse(packet())

    def test_disconnect_restart_and_changed_reservation(self):
        self.box.record(self.row, self.profile)
        body = self.box.next(7)
        self.assertEqual(body["frequency"], "14.25012")
        with patch("requests.post", side_effect=requests.Timeout):
            self.assertEqual(deliver("unused", "secret", body), "retry")
        self.box.db.close()
        self.box = Outbox(self.path)
        self.assertIsNone(self.box.next(8))
        self.assertEqual(self.box.next(7), body)
        self.profile["reservations"][0]["reservation"] = 13
        self.box.record(self.row, self.profile)
        self.assertIsNone(self.box.next(7))
        self.assertEqual(next(self.box.review(7))[1]["reservation"], 12)

    def test_confirmation_and_duplicates(self):
        self.box.record(self.row, self.profile)
        body = self.box.next(7)
        with patch("requests.post") as post:
            reply = post.return_value
            reply.status_code = 201
            reply.json.return_value = {"saved": True, "event_id": "unrelated"}
            self.assertEqual(deliver("unused", "secret", body), "retry")
            reply.json.return_value["event_id"] = body["event_id"]
            self.box.finish(body, deliver("unused", "secret", body))
        self.box.record(self.row, self.profile)
        self.assertIsNone(self.box.next(7))
        self.assertIn("Enviados 1", self.box.status(7))

    def test_wrong_station_band_or_mode(self):
        for change in (dict(station="EA1RFI"), dict(band="40m"), dict(mode="CW")):
            self.box.record(replace(self.row, **change), self.profile)
            self.assertIsNone(self.box.next(7))

    def test_edit_while_sending(self):
        self.box.record(self.row, self.profile)
        body = self.box.next(7)
        self.box.record(parse(packet("contactdelete")), self.profile)
        self.box.record(parse(packet("contactreplace", "EA2XYZ")), self.profile)
        self.box.finish(body, "sent")
        self.assertIsNone(self.box.next(7))
        reason, edited = next(self.box.review(7))
        self.assertEqual((reason, edited["call"]), ("contactreplace", "EA2XYZ"))
