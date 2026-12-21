"""Zugriff auf die Waterforce über /dev/hidrawN (keine zusätzlichen Bibliotheken nötig)."""
from __future__ import annotations

import contextlib
import fcntl
import glob
import os
import select
import time

from . import protocol as P

LOCK_PATH = "/run/lock/wfctl.lock"


class DeviceNotFound(RuntimeError):
    pass


def find_hidraw() -> str:
    want = f"HID_ID=0003:{P.VID:08X}:{P.PID:08X}"
    for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(node, "device", "uevent")) as f:
                if want in f.read().upper():
                    return "/dev/" + os.path.basename(node)
        except OSError:
            continue
    raise DeviceNotFound("Keine AORUS WATERFORCE (1044:7a4d) gefunden.")


@contextlib.contextmanager
def device_lock(blocking: bool = True):
    """Verhindert, dass Dienst und CLI gleichzeitig senden (z. B. während eines Uploads).

    Die Sperrdatei legt systemd-tmpfiles beim Start an (/run/lock ist nur für root
    beschreibbar). Fehlt sie und darf sie nicht angelegt werden, geht es ohne Sperre weiter.
    """
    old = os.umask(0)
    try:
        fd = os.open(LOCK_PATH, os.O_RDWR | os.O_CREAT, 0o666)
    except OSError:
        yield True
        return
    finally:
        os.umask(old)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except BlockingIOError:
        os.close(fd)
        yield False
        return
    try:
        yield True
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


class Waterforce:
    def __init__(self, path: str | None = None):
        self.path = path or find_hidraw()
        self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)

    def close(self) -> None:
        os.close(self.fd)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # --- Grundfunktionen -------------------------------------------------
    def send(self, pkt: bytes) -> None:
        if len(pkt) != P.REPORT_LEN:
            raise ValueError("Report muss 6144 Byte lang sein")
        view = memoryview(pkt)
        while view:
            try:
                n = os.write(self.fd, view)
            except BlockingIOError:
                select.select([], [self.fd], [], 1.0)
                continue
            if n == len(view):
                return
            raise IOError(f"Nur {n} von {len(view)} Byte gesendet")

    def _drain(self) -> None:
        while True:
            try:
                if not os.read(self.fd, 512):
                    return
            except BlockingIOError:
                return

    def request(self, pkt: bytes, timeout: float = 1.0) -> bytes:
        """Senden und auf die Antwort mit gleichem Opcode warten."""
        self._drain()
        self.send(pkt)
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"Keine Antwort auf 0x{pkt[1]:02X}")
            r, _, _ = select.select([self.fd], [], [], left)
            if not r:
                continue
            try:
                data = os.read(self.fd, 512)
            except BlockingIOError:
                continue
            if len(data) >= 2 and data[0] == P.PREFIX and data[1] == pkt[1]:
                return data

    # --- Befehle -------------------------------------------------------
    def firmware(self) -> str:
        r = self.request(P.packet(P.OP_FIRMWARE))
        return f"{r[2]}.{r[3]}"

    def status(self) -> P.Status:
        return P.parse_status(self.request(P.packet(P.OP_STATUS)))

    def get_mode(self) -> int:
        return self.request(P.packet(P.OP_MODE_GET))[2]

    def set_mode(self, mode: int) -> None:
        self.send(P.packet(P.OP_MODE_SET, mode))

    def set_pump(self, mode: str) -> None:
        for pkt in P.pump_packets(mode):
            self.send(pkt)

    def send_live(self, values: P.LiveValues) -> None:
        self.send(P.live_packet(values))

    def get_function(self) -> list[int]:
        r = self.request(P.packet(P.OP_FUNC_GET))
        return list(r[2:2 + P.FUNC_FLAG_COUNT + 1])

    def set_function(self, values: list[int]) -> None:
        self.send(P.packet(P.OP_FUNC_SET, bytes(values)))

    # --- Dateien -------------------------------------------------------
    def list_files(self, category: str) -> list[str]:
        cat, _ = P.CATEGORIES[category]
        self.send(P.packet(P.OP_DIR_OPEN, cat))
        time.sleep(0.5)  # im Mitschnitt ~0,5 s Pause zwischen F3 und F4
        count = self.request(P.packet(P.OP_DIR_COUNT, cat))[3]
        return [P.parse_dir_name(self.request(P.packet(P.OP_DIR_NAME, cat, i))) for i in range(count)]

    def free_kb(self) -> int:
        r = self.request(P.packet(P.OP_FREE, 0x42))
        return int.from_bytes(r[3:5], "little")

    def get_selection(self, category: str) -> tuple[int, list[int]]:
        _, mode = P.CATEGORIES[category]
        return P.parse_selection(self.request(P.packet(P.OP_PLAY_GET, mode)))

    def set_selection(self, category: str, interval: int, indices: list[int]) -> None:
        _, mode = P.CATEGORIES[category]
        self.send(P.packet(P.OP_PLAY_SET, mode, interval, bytes(indices)))

    def set_file_order(self, category: str, count: int) -> None:
        _, mode = P.CATEGORIES[category]
        self.send(P.packet(P.OP_FILE_ORDER, mode, bytes(range(1, count + 1))))

    def upload(self, name: str, data: bytes, progress=None) -> None:
        pkts = P.upload_packets(name, data)
        for i, pkt in enumerate(pkts, 1):
            self.send(pkt)
            if progress:
                progress(i, len(pkts))

    def delete(self, name: str) -> None:
        self.send(P.delete_packet(name))
