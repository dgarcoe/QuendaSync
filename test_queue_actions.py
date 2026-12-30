import unittest
from n1mm import parse
from test_n1mm import packet
from outbox import Outbox


class QueueActions(unittest.TestCase):
    def setUp(self):
        self.box = Outbox(":memory:")
        self.addCleanup(self.box.db.close)
        self.profile = dict(operator_id=1, reservations=[
            dict(reservation=23, callsign="EG1TEST", band="20m", mode="SSB")])
        self.box.record(parse(packet()), self.profile)
        self.body = self.box.next(1)

    def test_scoped_retry(self):
        self.box.finish(self.body, "stale")
        self.assertFalse(self.box.change(2, self.body, "stale", "pending"))
        self.assertTrue(self.box.change(1, self.body, "stale", "pending"))
        self.assertEqual(self.box.next(1), self.body)

    def test_edit_not_resubmitted(self):
        self.box.record(parse(packet("contactreplace")), self.profile)
        self.assertFalse(self.box.change(1, self.body, "contactreplace", "pending"))
        self.assertTrue(self.box.change(1, self.body, "contactreplace", "resolved"))
        self.assertEqual(self.box.rows(1, "Revisar"), [])
        self.assertIsNone(self.box.next(1))

    def test_adif_export(self):
        self.assertEqual(self.box.export(2), "")
        text = self.box.export(1)
        self.assertIn("<FREQ:8>14.25012", text)
        self.assertIn("<QSO_DATE:8>20261230", text)
        self.assertIn("<TIME_ON:6>124500", text)
        self.box.finish(self.body, "sent")
        self.assertEqual(self.box.export(1), "")

    def test_settings(self):
        self.box.save_port(12888)
        self.assertEqual(self.box.udp_port(), "12888")
