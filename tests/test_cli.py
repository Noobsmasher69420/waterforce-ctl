"""Prüft, dass die Kommandozeile den Live-Werte-Dienst nicht unnötig aussperrt."""
import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from wfctl import cli, device, ops


class FakeDevice:
    def __init__(self):
        self.function = [1, 0, 1, 1, 0, 0, 0, 0, 0, 5]
        self.sent = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def get_function(self):
        return list(self.function)

    def set_function(self, vals):
        self.sent.append(list(vals))

    def set_mode(self, mode):
        pass


class TestProbe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target, name, value in (
            (device, "LOCK_PATH", os.path.join(tmp.name, "lock")),
            (ops, "CONFIG_DIR", tmp.name),
            (ops, "FUNC_LABELS_FILE", os.path.join(tmp.name, "labels.json")),
        ):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.wf = FakeDevice()

    def probe(self, answer):
        with mock.patch.object(cli, "Waterforce", lambda path: self.wf), \
                mock.patch("builtins.input", answer), contextlib.redirect_stdout(io.StringIO()):
            cli.main(["function", "probe"])

    def test_daemon_can_send_while_probe_waits(self):
        free = []

        def answer(_):
            with device.device_lock(blocking=False) as got:
                free.append(got)
            return ""

        self.probe(answer)
        self.assertEqual(free, [True] * 9)
        self.assertEqual(self.wf.sent[-1], self.wf.function)

    def test_abort_restores_settings(self):
        with self.assertRaises(KeyboardInterrupt):
            self.probe(mock.Mock(side_effect=KeyboardInterrupt))
        self.assertEqual(self.wf.sent[-1], self.wf.function)


if __name__ == "__main__":
    unittest.main()
