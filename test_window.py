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
