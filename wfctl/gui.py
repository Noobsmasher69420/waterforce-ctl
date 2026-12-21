"""wfctl-gui – Qt-Oberfläche (PySide6) für die AORUS WATERFORCE X 360."""
from __future__ import annotations

import os
import subprocess
import sys
import traceback

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog,
    QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QRadioButton, QSpinBox, QTabWidget,
    QVBoxLayout, QWidget,
)

from . import __version__, ops
from . import protocol as P
from .device import DeviceNotFound, Waterforce, device_lock

MODE_LABELS = [
    ("enthusiast1", "Enthusiast 1"), ("enthusiast2", "Enthusiast 2"), ("enthusiast3", "Enthusiast 3"),
    ("enthusiast4", "Enthusiast 4"), ("enthusiast5", "Enthusiast 5"), ("function", "Function (Sensoren)"),
    ("text", "Custom Text"), ("image", "Custom Image"), ("gif", "Custom GIF"), ("video", "Custom Video"),
    ("chibi", "Chibi Time"), ("carousel", "Carousel"),
]
MEDIA_EXT = "Animationen und Videos (*.gif *.webp *.apng *.mp4 *.mkv *.webm *.mov)"

# Wird in Tests durch ein simuliertes Gerät ersetzt
open_device = Waterforce


# --- Hintergrundarbeit: alle Gerätezugriffe nacheinander in einem Thread --------------
class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int)


class _Job(QRunnable):
    def __init__(self, fn, signals: _Signals):
        super().__init__()
        self.fn, self.signals = fn, signals

    def run(self):
        try:
            result = self.fn(self.signals.progress.emit)
        except DeviceNotFound:
            self.signals.failed.emit("Waterforce nicht gefunden. Ist das USB-Kabel zur Pumpe angeschlossen?")
        except PermissionError:
            self.signals.failed.emit("Kein Zugriff auf das Gerät. Nach der Installation bitte einmal neu starten "
                                     "(udev-Regel).")
        except Exception as e:  # noqa: BLE001 – Fehler in der Oberfläche anzeigen
            traceback.print_exc()
            self.signals.failed.emit(str(e) or type(e).__name__)
        else:
            self.signals.done.emit(result)


class DeviceRunner(QObject):
    busy_changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self._pending = 0
        self._keep = set()

    @property
    def busy(self) -> bool:
        return self._pending > 0

    def run(self, task, on_done=None, on_error=None, on_progress=None, needs_device=True):
        """task(wf, progress) läuft im Hintergrund mit gesperrtem Gerät."""
        sig = _Signals()
        self._keep.add(sig)

        def fn(progress):
            if not needs_device:
                return task(None, progress)
            with device_lock(), open_device() as wf:
                return task(wf, progress)

        def finish():
            self._keep.discard(sig)
            self._pending -= 1
            if not self._pending:
                self.busy_changed.emit(False)

        sig.done.connect(lambda r: (on_done and on_done(r), finish()))
        sig.failed.connect(lambda m: ((on_error or self.default_error)(m), finish()))
        if on_progress:
            sig.progress.connect(on_progress)
        self._pending += 1
        if self._pending == 1:
            self.busy_changed.emit(True)
        self.pool.start(_Job(fn, sig))

    error = Signal(str)

    def default_error(self, msg):
        self.error.emit(msg)


# --- Tab: Status und Pumpe ---------------------------------------------------------
class StatusTab(QWidget):
    def __init__(self, runner: DeviceRunner):
        super().__init__()
        self.runner = runner
        self.pump = QLabel("–")
        self.duty = QLabel("–")
        self.coolant = QLabel("–")
        self.firmware = QLabel("–")
        self.service = QLabel("–")
        for lab in (self.pump, self.coolant):
            f = lab.font()
            f.setPointSizeF(f.pointSizeF() * 1.8)
            f.setBold(True)
            lab.setFont(f)

        values = QGroupBox("Kühlung")
        form = QFormLayout(values)
        form.addRow("Pumpe:", self.pump)
        form.addRow("Pumpenleistung:", self.duty)
        form.addRow("Kühlmittel:", self.coolant)

        pump_box = QGroupBox("Pumpenmodus")
        row = QHBoxLayout(pump_box)
        self.pump_group = QButtonGroup(self)
        for i, (key, text) in enumerate([("balanced", "Balanced"), ("turbo", "Turbo")]):
            rb = QRadioButton(text)
            rb.setProperty("mode", key)
            self.pump_group.addButton(rb, i)
            row.addWidget(rb)
        row.addStretch()
        apply = QPushButton("Übernehmen")
        apply.clicked.connect(self.apply_pump)
        row.addWidget(apply)

        info = QGroupBox("System")
        iform = QFormLayout(info)
        iform.addRow("Firmware:", self.firmware)
        iform.addRow("CPU-Werte ans Display:", self.service)

        lay = QVBoxLayout(self)
        lay.addWidget(values)
        lay.addWidget(pump_box)
        lay.addWidget(info)
        lay.addStretch()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.runner.run(lambda wf, _: wf.firmware(), lambda fw: self.firmware.setText(fw), lambda _: None)
        self.refresh()

    def refresh(self):
        self.service.setText(self._service_state())
        if self.runner.busy:  # Upload o. Ä. läuft gerade
            return
        self.runner.run(lambda wf, _: wf.status(), self.show_status, self.show_offline)

    @staticmethod
    def _service_state() -> str:
        try:
            r = subprocess.run(["systemctl", "is-active", "wfctl-sensord"], capture_output=True, text=True,
                               timeout=2)
            state = r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            state = "unbekannt"
        if state == "active":
            return "läuft (wfctl-sensord)"
        return "aus – einschalten mit: sudo systemctl enable --now wfctl-sensord"

    def show_status(self, st: P.Status):
        self.pump.setText(f"{st.pump_rpm} RPM")
        self.duty.setText(f"{st.pump_duty} %")
        self.coolant.setText(f"{st.coolant_temp} °C")
        # Turbo läuft mit 100 %, Balanced deutlich darunter (siehe Mitschnitt)
        if not self.pump_group.checkedButton():
            self.pump_group.button(1 if st.pump_duty >= 100 else 0).setChecked(True)

    def show_offline(self, msg):
        self.pump.setText("–")
        self.coolant.setText("–")
        self.duty.setText(msg)

    def apply_pump(self):
        btn = self.pump_group.checkedButton()
        if btn:
            mode = btn.property("mode")
            self.runner.run(lambda wf, _: wf.set_pump(mode))


# --- Tab: Display -----------------------------------------------------------------
class DisplayTab(QWidget):
    def __init__(self, runner: DeviceRunner):
        super().__init__()
        self.runner = runner
        self.values = None

        mode_box = QGroupBox("Display-Modus")
        mrow = QHBoxLayout(mode_box)
        self.mode = QComboBox()
        for key, text in MODE_LABELS:
            self.mode.addItem(text, key)
        mrow.addWidget(self.mode, 1)
        b = QPushButton("Anzeigen")
        b.clicked.connect(self.apply_mode)
        mrow.addWidget(b)

        func_box = QGroupBox("Function-Modus: angezeigte Werte")
        grid = QGridLayout(func_box)
        self.checks = []
        labels = ops.load_function_labels()
        for i in range(P.FUNC_FLAG_COUNT):
            cb = QCheckBox(labels.get(i + 1, f"Element {i + 1}"))
            self.checks.append(cb)
            grid.addWidget(cb, i // 3, i % 3)
        self.interval = QSpinBox()
        self.interval.setRange(1, 60)
        self.interval.setSuffix(" s")
        irow = QHBoxLayout()
        irow.addWidget(QLabel("Wechsel alle"))
        irow.addWidget(self.interval)
        irow.addStretch()
        apply = QPushButton("Übernehmen")
        apply.clicked.connect(self.apply_function)
        irow.addWidget(apply)
        grid.addLayout(irow, 3, 0, 1, 3)
        hint = QLabel("Unbenannte Elemente zuordnen: im Terminal <code>wfctl function probe</code>.")
        hint.setWordWrap(True)
        hint.setEnabled(False)
        grid.addWidget(hint, 4, 0, 1, 3)

        lay = QVBoxLayout(self)
        lay.addWidget(mode_box)
        lay.addWidget(func_box)
        lay.addStretch()
        self.load()

    def load(self):
        def task(wf, _):
            return wf.get_mode(), wf.get_function()
        self.runner.run(task, self.show)

    def show(self, res):
        mode, vals = res
        self.values = vals
        idx = self.mode.findData(P.MODE_NAMES.get(mode))
        if idx >= 0:
            self.mode.setCurrentIndex(idx)
        for cb, v in zip(self.checks, vals):
            cb.setChecked(bool(v))
        self.interval.setValue(vals[P.FUNC_INTERVAL_POS] or 5)

    def apply_mode(self):
        code = P.MODES[self.mode.currentData()]
        self.runner.run(lambda wf, _: wf.set_mode(code))

    def apply_function(self):
        vals = list(self.values or [0] * (P.FUNC_FLAG_COUNT + 1))
        for i, cb in enumerate(self.checks):
            vals[i] = int(cb.isChecked())
        vals[P.FUNC_INTERVAL_POS] = self.interval.value()
        self.values = vals
        self.runner.run(lambda wf, _: wf.set_function(vals))


# --- Tab: GIFs --------------------------------------------------------------------
class GifList(QListWidget):
    files_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.files_dropped.emit(paths)


class GifTab(QWidget):
    def __init__(self, runner: DeviceRunner):
        super().__init__()
        self.runner = runner
        self.queue: list[str] = []

        self.list = GifList()
        self.list.files_dropped.connect(self.enqueue)
        self.free = QLabel()
        self.progress = QProgressBar()
        self.progress.hide()
        self.state = QLabel()

        self.interval = QSpinBox()
        self.interval.setRange(1, 60)
        self.interval.setValue(5)
        self.interval.setSuffix(" s")
        self.fit = QComboBox()
        self.fit.addItem("füllend beschneiden", "crop")
        self.fit.addItem("ganz zeigen (Rand)", "pad")
        self.play_after = QCheckBox("nach dem Hochladen abspielen")
        self.play_after.setChecked(True)

        b_add = QPushButton(QIcon.fromTheme("list-add"), "Hochladen …")
        b_add.clicked.connect(self.pick)
        b_del = QPushButton(QIcon.fromTheme("edit-delete"), "Löschen")
        b_del.clicked.connect(self.delete)
        b_play = QPushButton(QIcon.fromTheme("media-playback-start"), "Angehakte abspielen")
        b_play.clicked.connect(self.play)
        b_ref = QPushButton(QIcon.fromTheme("view-refresh"), "Aktualisieren")
        b_ref.clicked.connect(self.refresh)

        top = QHBoxLayout()
        top.addWidget(QLabel("Haken = wird abgespielt (mehrere im Wechsel). GIFs einfach hierher ziehen."), 1)
        top.addWidget(b_ref)
        playrow = QHBoxLayout()
        playrow.addWidget(QLabel("Wechsel alle"))
        playrow.addWidget(self.interval)
        playrow.addStretch()
        playrow.addWidget(b_del)
        playrow.addWidget(b_play)
        uprow = QHBoxLayout()
        uprow.addWidget(QLabel("Bildausschnitt:"))
        uprow.addWidget(self.fit)
        uprow.addWidget(self.play_after)
        uprow.addStretch()
        uprow.addWidget(b_add)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.list, 1)
        lay.addLayout(playrow)
        lay.addLayout(uprow)
        lay.addWidget(self.progress)
        lay.addWidget(self.state)
        lay.addWidget(self.free)
        self.refresh()

    # Anzeige
    def refresh(self):
        def task(wf, _):
            names = wf.list_files("gif")
            interval, sel = wf.get_selection("gif")
            return names, interval, sel, wf.free_kb()
        self.runner.run(task, self.show)

    def show(self, res):
        names, interval, sel, free = res
        self.list.clear()
        for i, n in enumerate(names, 1):
            it = QListWidgetItem(QIcon.fromTheme("video-x-generic"), n)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if i in sel else Qt.Unchecked)
            self.list.addItem(it)
        if interval:
            self.interval.setValue(interval)
        self.free.setText(f"Freier Speicher auf dem Gerät: {free / 1024:.1f} MB")

    def checked(self) -> list[int]:
        return [i + 1 for i in range(self.list.count()) if self.list.item(i).checkState() == Qt.Checked]

    # Aktionen
    def play(self):
        sel = self.checked()
        if not sel:
            QMessageBox.information(self, "Abspielen", "Bitte mindestens ein GIF anhaken.")
            return
        interval = self.interval.value()
        self.runner.run(lambda wf, _: ops.play_gifs(wf, sel, interval),
                        lambda _: self.state.setText("Wird abgespielt."))

    def delete(self):
        it = self.list.currentItem()
        if not it:
            QMessageBox.information(self, "Löschen", "Bitte ein GIF in der Liste auswählen.")
            return
        name = it.text()
        if QMessageBox.question(self, "Löschen", f"„{name}“ vom Gerät löschen?") != QMessageBox.Yes:
            return
        self.state.setText(f"Lösche {name} …")
        self.runner.run(lambda wf, _: ops.delete_gif(wf, name),
                        lambda t: (self.state.setText(f"Gelöscht: {t}"), self.refresh()))

    def pick(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "GIF hochladen", os.path.expanduser("~"), MEDIA_EXT)
        self.enqueue(paths)

    def enqueue(self, paths):
        was_idle = not self.queue
        self.queue += [p for p in paths if os.path.isfile(p)]
        if was_idle and self.queue:
            self._next()

    def _next(self):
        if not self.queue:
            self.progress.hide()
            self.refresh()
            return
        path = self.queue[0]
        from .media import convert, device_name
        name = device_name(path)
        fit = self.fit.currentData()
        play = self.play_after.isChecked() and len(self.queue) == 1
        interval = self.interval.value()
        self.progress.setValue(0)
        self.progress.show()
        self.state.setText(f"Wandle {os.path.basename(path)} um …")

        def convert_task(_, __):
            return convert(path, fit)

        def converted(data):
            self.state.setText(f"Lade {name} hoch ({len(data) / 1024:.0f} KB) …")
            self.runner.run(
                lambda wf, progress: ops.upload_gif(wf, name, data, play, interval,
                                                    lambda i, n: progress(100 * i // n)),
                uploaded, failed, self.progress.setValue)

        def uploaded(_):
            self.state.setText(f"Hochgeladen: {name}" + (" – wird abgespielt" if play else ""))
            self.queue.pop(0)
            self._next()

        def failed(msg):
            QMessageBox.warning(self, "Hochladen fehlgeschlagen", f"{os.path.basename(path)}:\n{msg}")
            self.state.setText("")
            self.queue.pop(0)
            self._next()

        self.runner.run(convert_task, converted, failed, needs_device=False)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AORUS WATERFORCE X 360")
        self.setWindowIcon(QIcon.fromTheme("cpu", QIcon.fromTheme("preferences-system")))
        self.runner = DeviceRunner()
        self.runner.error.connect(lambda m: self.statusBar().showMessage(m, 8000))
        tabs = QTabWidget()
        tabs.addTab(StatusTab(self.runner), QIcon.fromTheme("speedometer"), "Status && Pumpe")
        tabs.addTab(DisplayTab(self.runner), QIcon.fromTheme("video-display"), "Display")
        tabs.addTab(GifTab(self.runner), QIcon.fromTheme("image-gif", QIcon.fromTheme("folder-videos")), "GIFs")
        self.setCentralWidget(tabs)
        self.resize(640, 520)
        self.statusBar().showMessage(f"wfctl {__version__}", 3000)

    def closeEvent(self, e):
        self.runner.pool.waitForDone(5000)
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("wfctl")
    app.setDesktopFileName("wfctl-gui")
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
