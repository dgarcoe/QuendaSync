"""Radio telemetry and WSJT-X / JTDX QSO Logged messages."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from io import BytesIO
import re
import struct
from time import monotonic

# Frequency ranges in kHz, consistent with QuendAward's ADIF band lookup.
RANGES = (
    (1800, 2000, "160m"), (3500, 4000, "80m"), (5060, 5450, "60m"),
    (7000, 7300, "40m"), (10100, 10150, "30m"), (14000, 14350, "20m"),
    (18068, 18168, "17m"), (21000, 21450, "15m"), (24890, 24990, "12m"),
    (28000, 29700, "10m"), (40000, 45000, "8m"), (50000, 54000, "6m"),
    (144000, 148000, "2m"), (420000, 450000, "70cm"),
)


def band_for(hz):
    return next((band for low, high, band in RANGES if low*1000 <= hz <= high*1000), "")


def mode_for(mode):
    mode = mode.strip().upper()
    return "SSB" if mode in ("USB", "LSB", "PH") else mode


@dataclass(frozen=True)
class Radio:
    hz: int
    mode: str
    seen: float

    def banner(self, profile):
        band = band_for(self.hz)
        text = f"N1MM TX · {self.hz / 1000:.2f} kHz · {band or 'Banda desconocida'} · {self.mode}"
        if monotonic() - self.seen > 30:
            return text + " · Última lectura sin actualizar", "#53667a"
        if not profile:
            return text, "#53667a"
        slots = profile["reservations"]
        if not slots:
            return text + " · Sin reserva activa", "#ad342c"
        if not any(s["band"] == band for s in slots):
            return text + " · Banda sin reservar", "#ad342c"
        if not any((s["band"], s["mode"]) == (band, self.mode) for s in slots):
            return text + " · Modo sin reservar en esta banda", "#ad342c"
        return text + " · Banda y modo coinciden", "#126659"


def telemetry(fields):
    if fields.get("activeradionr") and fields.get("radionr") != fields["activeradionr"]:
        return None
    hz = int(fields.get("txfreq") or 0) * 10
    if not hz and fields.get("issplit", "").lower() not in ("true", "1"):
        hz = int(fields.get("freq") or 0) * 10
    mode = mode_for(fields.get("mode", ""))
    if 0 < hz <= 10**12 and re.fullmatch("[A-Z0-9-]{1,12}", mode):
        return Radio(hz, mode, monotonic())


def digital(packet, contact):
    """Read the common type 5 fields. Ignore type 12 to avoid a second copy."""
    stream = BytesIO(packet)

    def number(fmt):
        fmt = ">" + fmt
        return struct.unpack(fmt, stream.read(struct.calcsize(fmt)))[0]

    def string():
        length = number("I")
        if length == 0xffffffff:
            return ""
        if length > 16384:
            raise ValueError
        data = stream.read(length)
        if len(data) != length:
            raise ValueError
        return data.decode("utf-8").strip()

    def timestamp():
        day, ms, spec = number("q"), number("I"), number("B")
        if ms >= 86400000 or spec not in (1, 2):
            raise ValueError
        offset = number("i") if spec == 2 else 0
        if abs(offset) > 86400:
            raise ValueError
        return datetime(1970, 1, 1) + timedelta(days=day-2440588, milliseconds=ms, seconds=-offset)

    try:
        if number("I") != 0xadbccbda or number("I") not in (2, 3) or number("I") != 5:
            return None
        instance = string().upper()
        origin = "JTDX" if instance.startswith("JTDX") else (
            "WSJT-X" if instance.startswith("WSJT-X") else "QuendaSync")
        timestamp()  # End of contact
        call = string().upper()
        string()  # DX grid
        hz, mode = number("Q"), string().upper()
        sent, received = string(), string()
        string(), string(), string()  # Power, comment, name
        utc = timestamp().replace(microsecond=0)
        string()  # Individual operator
        station = string().upper()
        if not all(re.fullmatch(r"[A-Z0-9/-]{1,20}", item) for item in (call, station)):
            return None
        if mode not in ("FT8", "FT4") or not 0 < hz <= 10**12:
            return None
        band = band_for(hz) or "?"
        key = ("digital", station, call, utc.isoformat(), band, mode)
        return contact(key, "contactinfo", utc, station, call, band, mode, hz, sent, received, origin)
    except (ValueError, OverflowError, struct.error):
        return None


def station_updates(profile, radio, share):
    """Match one fresh TX reading to at most one reservation."""
    slots = profile["reservations"]
    candidates = []
    if share and radio and monotonic() - radio.seen <= 30:
        candidates = [s for s in slots if s["band"] == band_for(radio.hz)
                      and s["mode"] == radio.mode]
    return tuple((s["reservation"], s["mode"], radio.hz if candidates == [s] else 0)
                 for s in slots)
