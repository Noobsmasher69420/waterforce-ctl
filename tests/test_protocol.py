"""Prüft die erzeugten Pakete gegen Luks USB-Mitschnitte vom Gigabyte Control Center."""
import hashlib
import json
import os
import unittest

from wfctl import protocol as P

HERE = os.path.dirname(__file__)


def nz(pkt: bytes) -> str:
    return pkt.rstrip(b"\0").hex(" ")


class TestPackets(unittest.TestCase):
    def test_length(self):
        self.assertEqual(len(P.packet(P.OP_STATUS)), 6144)

    def test_live(self):
        # Mitschnitt: 99 e0 00 34 18 05 00 0c 00 00 0d 3c
        v = P.LiveValues(cpu_temp=52.2, threads=24, clock_mhz=4996, cores=12, load=13, power=60)
        self.assertEqual(nz(P.live_packet(v)), "99 e0 00 34 18 05 00 0c 00 00 0d 3c")
        v = P.LiveValues(cpu_temp=64, threads=24, clock_mhz=4900, cores=12, load=10, power=57)
        self.assertEqual(nz(P.live_packet(v)), "99 e0 00 40 18 04 09 0c 00 00 0a 39")

    def test_pump(self):
        self.assertEqual([nz(p) for p in P.pump_packets("turbo")], ["99 e5 01", "99 e5 02 04", "99 b6"])
        self.assertEqual([nz(p) for p in P.pump_packets("balanced")], ["99 e5 01", "99 e5 02", "99 b6"])

    def test_mode(self):
        self.assertEqual(nz(P.packet(P.OP_MODE_SET, P.MODES["gif"])), "99 e7 09")
        self.assertEqual(nz(P.packet(P.OP_MODE_SET, P.MODES["carousel"])), "99 e7 0c")

    def test_delete(self):
        self.assertEqual(P.delete_packet("catclap.mkv").rstrip(b"\0"), b"\x99\xfe\x0eB:/catclap.mkv")

    def test_selection(self):
        self.assertEqual(nz(P.packet(P.OP_PLAY_SET, 0x09, 5, bytes([1, 2]))), "99 f6 09 05 01 02")
        self.assertEqual(nz(P.packet(P.OP_FILE_ORDER, 0x09, bytes([1, 2, 3]))), "99 f0 09 01 02 03")
        r = bytes.fromhex("99fd090502") + bytes(251)
        self.assertEqual(P.parse_selection(r), (5, [2]))

    def test_status(self):
        r = bytes.fromhex("99da000000d50c004864 00f3001e".replace(" ", "")) + bytes(242)
        st = P.parse_status(r)
        self.assertEqual((st.pump_rpm, st.pump_duty, st.coolant_temp, st.fan_rpm), (3285, 100, 30, 0))

    def test_dir_name(self):
        r = bytes.fromhex("99f5020100136769706879") + b"-downsized.mkv" + bytes(200)
        self.assertEqual(P.parse_dir_name(r), "giphy-downsized.mkv")

    @unittest.skipUnless(os.path.exists(os.environ.get("WFCTL_CATCLAP", "/nonexistent")),
                         "WFCTL_CATCLAP (catclap.mkv aus dem Mitschnitt) nicht gesetzt")
    def test_upload_matches_capture(self):
        with open(os.path.join(HERE, "fixtures", "catclap_upload.json")) as f:
            fx = json.load(f)
        with open(os.environ["WFCTL_CATCLAP"], "rb") as f:
            data = f.read()
        pkts = P.upload_packets("catclap.mkv", data)
        self.assertEqual(pkts[0].rstrip(b"\0").hex(), fx["upload_start"])
        self.assertEqual(pkts[-1].rstrip(b"\0").hex(), fx["upload_end"])
        chunks = pkts[1:-1]
        self.assertEqual(len(chunks), len(fx["chunk_sha256"]))
        for i, (pkt, want) in enumerate(zip(chunks, fx["chunk_sha256"])):
            n = P.CHUNK_DATA if i < len(chunks) - 1 else len(data) - P.CHUNK_DATA * (len(chunks) - 1)
            self.assertEqual(hashlib.sha256(pkt[:3 + n]).hexdigest(), want, f"Block {i}")


if __name__ == "__main__":
    unittest.main()
