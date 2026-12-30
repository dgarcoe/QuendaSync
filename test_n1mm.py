import socket
import unittest

from n1mm import Receiver, parse


def packet(event="contactinfo", call="EA2ABC", ident="123"):
    radio = "" if event == "contactdelete" else (
        "<mode>USB</mode><txfreq>1425012</txfreq><snt>59</snt><rcv>57</rcv>")
    return (f"<{event}><app>N1MM</app><timestamp>2026-12-30 12:45:00</timestamp>"
            f"<call>{call}</call><mycall>EG1TEST</mycall><band>14</band>"
            f"<ID>{ident}</ID>{radio}</{event}>").encode()


class ReceiverTests(unittest.TestCase):
    def test_fields(self):
        row = parse(packet())
        self.assertEqual((row.tx_hz, row.mode, row.band), (14250120, "SSB", "20m"))
        self.assertEqual((row.sent, row.received), ("59", "57"))
        self.assertIn("14250.12 kHz", row.summary())

    def test_reject(self):
        for data in [b"bad", b"<radioinfo/>", b"<!DOCTYPE x>"+packet(), b"x"*33000,
                     packet(call=""), packet().replace(b"1425012", b"bad"), b"\xff"]:
            self.assertIsNone(parse(data))

    def test_loopback(self):
        listener = Receiver(0)
        self.addCleanup(listener.close)
        address = listener.sock.getsockname()
        self.assertEqual(address[0], "127.0.0.1")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            def send(data):
                sender.sendto(data, address)
                return listener.read()
            self.assertFalse(send(b"bad"))
            self.assertTrue(send(packet()))
            self.assertFalse(send(packet()))
            self.assertTrue(send(packet("contactdelete")))
            self.assertIn("Borrado", next(iter(listener.recent.values())).summary())
            self.assertTrue(send(packet("contactreplace", "EA2XYZ")))
            self.assertEqual(len(listener.recent), 1)
            self.assertEqual(next(iter(listener.recent.values())).call, "EA2XYZ")
            for n in range(60):
                send(packet(ident=str(n)))
            self.assertEqual(len(listener.recent), 50)
