"""Pakete des Waterforce-USB-Protokolls (aus USB-Mitschnitten des Gigabyte Control Center).

Jede OUT-Nachricht ist ``0x99 <opcode> <daten>`` und wird auf 6144 Byte mit Nullen
aufgefüllt. Antworten kommen als 256-Byte-Reports und beginnen mit ``0x99 <opcode>``.
"""
from __future__ import annotations

from dataclasses import dataclass

VID = 0x1044
PID = 0x7A4D
REPORT_LEN = 6144
PREFIX = 0x99
CHUNK_DATA = REPORT_LEN - 3  # 6141 Nutzbytes pro Upload-Report

# Opcodes
OP_STATUS = 0xDA
OP_FIRMWARE = 0xD6
OP_LIVE = 0xE0
OP_FUNC_SET = 0xE2
OP_FUNC_GET = 0xDF
OP_PUMP = 0xE5
OP_APPLY = 0xB6
OP_MODE_SET = 0xE7
OP_MODE_GET = 0xE8
OP_MODE_PARAM = 0xEA
OP_UPLOAD_CTRL = 0xF1
OP_UPLOAD_DATA = 0xF2
OP_DIR_OPEN = 0xF3
OP_DIR_COUNT = 0xF4
OP_DIR_NAME = 0xF5
OP_PLAY_SET = 0xF6
OP_PLAY_GET = 0xFD
OP_FILE_ORDER = 0xF0
OP_FREE = 0xFA
OP_DELETE = 0xFE

MODES = {
    "enthusiast1": 0x01,
    "enthusiast2": 0x02,
    "enthusiast3": 0x03,
    "enthusiast4": 0x04,
    "enthusiast5": 0x05,
    "function": 0x06,
    "text": 0x07,
    "image": 0x08,
    "gif": 0x09,
    "video": 0x0A,
    "chibi": 0x0B,
    "carousel": 0x0C,
}
MODE_NAMES = {v: k for k, v in MODES.items()}

# Dateikategorien für F3/F4/F5 und der zugehörige Modus für F0/F6/FD
CATEGORIES = {"image": (0x01, 0x08), "gif": (0x02, 0x09), "video": (0x03, 0x0A)}

PUMP_MODES = {"balanced": 0x00, "turbo": 0x04}

# Function-Modus: Bytes 2..8 schalten die 7 Anzeigen. Sicher ist nur Byte 5 = CPU Model.
FUNC_FLAG_COUNT = 9   # Bytes 2..10 im E2-Paket
FUNC_INTERVAL_POS = 9  # Index innerhalb der Nutzdaten (Byte 11 im Paket)


def packet(opcode: int, *data: int | bytes) -> bytes:
    body = bytearray([PREFIX, opcode])
    for d in data:
        if isinstance(d, (bytes, bytearray)):
            body += d
        else:
            body.append(d & 0xFF)
    if len(body) > REPORT_LEN:
        raise ValueError("Paket zu lang")
    return bytes(body) + bytes(REPORT_LEN - len(body))


def _clamp(v: float) -> int:
    return max(0, min(255, int(round(v))))


@dataclass
class LiveValues:
    cpu_temp: float      # °C
    threads: int
    clock_mhz: float
    cores: int
    load: float          # %
    power: float         # W


def live_packet(v: LiveValues) -> bytes:
    """``99 E0``: Live-Werte, die das Control Center alle 2 s schickt."""
    temp = max(0, min(0xFFFF, int(round(v.cpu_temp))))
    tenths = max(0, int(round(v.clock_mhz / 100.0)))  # 5100 MHz -> 51 -> "05 01"
    ghz, dec = divmod(tenths, 10)
    return packet(
        OP_LIVE,
        temp >> 8, temp & 0xFF,
        _clamp(v.threads),
        _clamp(ghz), dec,
        _clamp(v.cores),
        0, 0,
        _clamp(v.load),
        _clamp(v.power),
    )


@dataclass
class Status:
    fan_rpm: int
    pump_rpm: int
    fan_duty: int
    pump_duty: int
    coolant_temp: int


def parse_status(r: bytes) -> Status:
    """Antwort auf ``99 DA`` (gleiche Belegung wie im Kerneltreiber gigabyte_waterforce)."""
    return Status(
        fan_rpm=int.from_bytes(r[2:4], "little"),
        pump_rpm=int.from_bytes(r[5:7], "little"),
        fan_duty=r[8],
        pump_duty=r[9],
        coolant_temp=r[13],
    )


def pump_packets(mode: str) -> list[bytes]:
    """Pumpenmodus wie im Mitschnitt: Lüfterkanal 00, Pumpenkanal, dann Übernehmen."""
    return [packet(OP_PUMP, 0x01, 0x00), packet(OP_PUMP, 0x02, PUMP_MODES[mode]), packet(OP_APPLY)]


def upload_packets(name: str, data: bytes) -> list[bytes]:
    """Datei hochladen: F1 01 (Start), F2-Datenblöcke, F1 02 (Ende)."""
    raw_name = name.encode("ascii")
    size = len(data).to_bytes(4, "big")
    pkts = [packet(OP_UPLOAD_CTRL, 0x01, size, len(raw_name) + 1, raw_name)]
    for off in range(0, len(data), CHUNK_DATA):
        chunk = data[off:off + CHUNK_DATA]
        pkts.append(packet(OP_UPLOAD_DATA, len(chunk) & 0xFF, chunk))
    pkts.append(packet(OP_UPLOAD_CTRL, 0x02, size))
    return pkts


def delete_packet(name: str) -> bytes:
    path = ("B:/" + name).encode("ascii")
    return packet(OP_DELETE, len(path), path)


def parse_dir_name(r: bytes) -> str:
    """Antwort auf ``99 F5 <kat> <idx>``: ``99 f5 kat idx 00 <len> <name>``."""
    n = r[5]
    return r[6:6 + n].decode("ascii", "replace")


def parse_selection(r: bytes) -> tuple[int, list[int]]:
    """Antwort auf ``99 FD <modus>``: Intervall und ausgewählte Dateien (1-basiert)."""
    interval = r[3]
    sel = []
    for b in r[4:]:
        if b == 0:
            break
        sel.append(b)
    return interval, sel
