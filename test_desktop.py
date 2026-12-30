import keyring
import unittest
from unittest.mock import Mock, patch
from threading import Event
from queue import Queue

import desktop
import quendasync as auth


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.keys = self.enterContext(patch.object(auth, "keyring", wraps=auth.keyring))
        self.keys.errors = keyring.errors
        self.keys.get_password.return_value = None
        self.keys.delete_password = Mock()
        self.login = self.enterContext(patch.object(auth, "login"))
        self.post = self.enterContext(patch.object(auth.requests, "post"))

    def test_first_start(self):
        self.assertIsNone(auth.connect(silent=True))
        self.login.assert_not_called()

    def test_expired(self):
        self.keys.get_password.return_value = "expired"
        self.post.return_value.status_code = 400
        self.post.return_value.json.return_value = {"error": "invalid_grant"}
        self.assertIsNone(auth.connect(silent=True))
        self.keys.delete_password.assert_called_once()
        self.login.assert_not_called()

    def test_reservations(self):
        data = {"username": "EA1RFI", "reservations": []}
        self.assertIn("Sin reservas activas", auth.describe(data))
        data["reservations"] = [
            dict(callsign="EG1TEST", band="20m", mode="CW"),
            dict(callsign="EG2TEST", band="40m", mode="SSB"),
        ]
        self.assertEqual(auth.describe(data).splitlines()[1:],
                         ["EG1TEST  ·  20m  ·  CW", "EG2TEST  ·  40m  ·  SSB"])

    def test_poll_reuses_access(self):
        with patch.object(auth, "_access", "valid"), patch.object(
            auth, "_deadline", float("inf")
        ), patch.object(auth, "station", return_value={"username": "EA1RFI", "reservations": []}):
            self.assertIn("Sin reservas activas", auth.connect(poll=True))
        self.post.assert_not_called()
        self.keys.get_password.assert_not_called()

    def test_cancel(self):
        self.login.return_value = None
        cancel = Event()
        cancel.set()
        self.assertIsNone(auth.connect(cancel=cancel))
        self.login.assert_called_once_with(cancel)
        self.keys.set_password.assert_not_called()

    def test_failed_logout_preserves_session(self):
        self.keys.get_password.return_value = "saved"
        self.post.side_effect = auth.requests.ConnectionError()
        results = Queue()
        desktop.run_action("logout", Event(), results)
        self.keys.delete_password.assert_not_called()
        ui = desktop.Desktop.__new__(desktop.Desktop)
        ui.root = Mock()
        ui.results, ui.closing, ui.action = results, False, "logout"
        ui.status, ui.detail, ui.button = Mock(), Mock(), Mock()
        ui.operator = "Conectado como EA1RFI"
        ui.poll()
        self.assertEqual(ui.operator, "Conectado como EA1RFI")
        self.assertIn("conexión", ui.detail.configure.call_args.kwargs["text"])


if __name__ == "__main__":
    unittest.main()
