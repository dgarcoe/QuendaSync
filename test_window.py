import os
import sys
import tkinter as tk
import unittest
from unittest.mock import patch

import desktop
from outbox import Outbox
from test_n1mm import packet
from n1mm import parse


@unittest.skipUnless(sys.platform == "win32" or os.getenv("DISPLAY"), "Requires a display")
class WindowTests(unittest.TestCase):
    def test_queue(self):
        self.enterContext(patch.object(desktop.auth, "current", None))
        root = tk.Tk()
        self.addCleanup(root.destroy)
        box = Outbox(":memory:")
        self.addCleanup(box.db.close)
        with patch.object(desktop, "Outbox", return_value=box), patch.object(desktop.Desktop, "start"):
            app = desktop.Desktop(root)
        m = app.monitor
        self.addCleanup(m.stop)
        m.profile = {"operator_id": 1, "reservations": []}
        m.capture(parse(packet()))
        m.process()
        root.update()
        key, = m.table.get_children()
        m.table.selection_set(key)
        root.update()
        self.assertEqual(m.table.item(key, "values")[-2:], ("Revisar", "Sin reserva activa"))
        self.assertEqual(str(m.retry_btn["state"]), "disabled")
        with patch.object(desktop.messagebox, "askyesno", return_value=True):
            m.resolve_btn.invoke()
        self.assertEqual(m.table.item(key, "values")[-2], "Resuelto")
        m.profile = None
        m.process()
        self.assertFalse(m.table.get_children())

    def test_compare_after_release(self):
        from unittest.mock import Mock
        from reconcile_ui import Review
        import time

        root = tk.Tk()
        self.addCleanup(root.destroy)
        box = Outbox(":memory:")
        self.addCleanup(box.db.close)
        profile = {"operator_id": 1, "reservations": []}
        monitor = Mock(table=root, box=box, profile=profile)
        monitor.selected.return_value = None
        box.record(parse(packet()), profile)
        result = dict(station="EG1TEST", owner=1, award=9, locked=False,
                      rows=[], removed=[], reservations=[dict(
                          id=31, start="2026-12-30T12:00:00", end="2026-12-30T13:00:00",
                          band="20m", mode="SSB")])
        with patch.object(desktop.auth, "current", (profile, "dummy", 999999999)), \
                patch("reconcile_ui.requests.get") as get:
            get.return_value.status_code = 200
            get.return_value.json.return_value = result
            review = Review(monitor)
            review.station.set("EG1TEST")
            review.load()
            deadline = time.monotonic() + 2
            while review.busy and time.monotonic() < deadline:
                root.update()
            review.select_missing()
            root.update()
            self.assertEqual(len(review.selection()), 1)
            with patch("reconcile_ui.messagebox.askyesno", return_value=True):
                review.add.invoke()
            self.assertEqual(box.next(1)["reservation"], 31)
