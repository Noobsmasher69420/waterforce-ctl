"""wfctl – Kommandozeile für die AORUS WATERFORCE X 360."""
from __future__ import annotations

import argparse
import signal
import sys
import time

from . import __version__
from . import ops
from . import protocol as P
from .device import DeviceNotFound, Waterforce, device_lock


LOCK_WARN_AFTER = 15  # so viele ausgelassene Sendungen in Folge (~30 s), dann Hinweis im Journal


def _open(args) -> Waterforce:
    return Waterforce(args.device)


# --- Status / Modus / Pumpe -------------------------------------------------
def cmd_status(args):
    with device_lock(), _open(args) as wf:
        st = wf.status()
        mode = wf.get_mode()
        print(f"Gerät:        {wf.path}")
        print(f"Firmware:     {wf.firmware()}")
        print(f"Display:      {P.MODE_NAMES.get(mode, hex(mode))}")
        print(f"Pumpe:        {st.pump_rpm} RPM ({st.pump_duty} %)")
        print(f"Kühlmittel:   {st.coolant_temp} °C")
        if st.fan_rpm:
            print(f"Lüfter:       {st.fan_rpm} RPM ({st.fan_duty} %)")


def cmd_mode(args):
    with device_lock(), _open(args) as wf:
        if args.name is None:
            print(P.MODE_NAMES.get(wf.get_mode(), "?"))
            return
        wf.set_mode(P.MODES[args.name])


def cmd_pump(args):
    with device_lock(), _open(args) as wf:
        wf.set_pump(args.mode)
    print(f"Pumpenmodus: {args.mode}")


# --- Live-Werte ---------------------------------------------------------------
def cmd_live(args):
    from .sensors import LiveCollector
    c = LiveCollector()
    time.sleep(1)
    v = c.collect()
    print(f"CPU {v.cpu_temp:.1f} °C, {v.clock_mhz / 1000:.1f} GHz, {v.cores} Kerne/{v.threads} Threads, "
          f"Last {v.load:.0f} %, {v.power:.0f} W")
    print("Paket:", P.live_packet(v)[:12].hex(" "))


def cmd_daemon(args):
    from .sensors import LiveCollector
    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    collector = LiveCollector()
    wf = None
    warned = False
    skipped = 0
    while not stop:
        time.sleep(args.interval)
        values = collector.collect()
        try:
            if wf is None:
                wf = _open(args)
                print(f"Verbunden mit {wf.path}", flush=True)
                warned = False
            with device_lock(blocking=False) as got:
                if got:
                    wf.send_live(values)
                    skipped = 0
                else:
                    skipped += 1
                    if skipped == LOCK_WARN_AFTER:
                        print("Gerät ist länger durch ein anderes wfctl gesperrt, "
                              "das Display zeigt so lange alte CPU-Werte.", flush=True)
        except (DeviceNotFound, OSError) as e:
            if not warned:
                print(f"Warte auf Gerät: {e}", flush=True)
                warned = True
            if wf:
                try:
                    wf.close()
                except OSError:
                    pass
            wf = None
    if wf:
        wf.close()


# --- Function-Anzeige -------------------------------------------------------
def _fmt_func(vals):
    flags = " ".join(f"{i}:{'an' if v else 'aus'}" for i, v in enumerate(vals[:P.FUNC_FLAG_COUNT], 1))
    return f"{flags}  Intervall {vals[P.FUNC_INTERVAL_POS]} s"


def cmd_function(args):
    if args.action == "probe":
        return _probe_function(args)
    with device_lock(), _open(args) as wf:
        vals = wf.get_function()
        if args.action == "show":
            labels = ops.load_function_labels()
            for i, v in enumerate(vals[:P.FUNC_FLAG_COUNT], 1):
                print(f"  {i}  {'an ' if v else 'aus'}  {labels.get(i, '?')}")
            print(f"  Intervall {vals[P.FUNC_INTERVAL_POS]} s")
            return
        for i in args.on or []:
            vals[i - 1] = 1
        for i in args.off or []:
            vals[i - 1] = 0
        if args.interval:
            vals[P.FUNC_INTERVAL_POS] = args.interval
        wf.set_function(vals)
        print(_fmt_func(vals))


def _probe_function(args):
    """Jedes Element einzeln einschalten, Nutzer notiert die Anzeige.

    Die Sperre gilt nur für die einzelnen Befehle, nicht während der Eingabe. Sonst kann
    der Dienst keine Live-Werte schicken und das Display bleibt auf dem letzten Wert stehen.
    """
    result = {}
    with _open(args) as wf:
        with device_lock():
            original = wf.get_function()
            wf.set_mode(P.MODES["function"])
        try:
            for i in range(1, P.FUNC_FLAG_COUNT + 1):
                test = [0] * P.FUNC_FLAG_COUNT + [original[P.FUNC_INTERVAL_POS] or 5]
                test[i - 1] = 1
                with device_lock():
                    wf.set_function(test)
                result[i] = input(f"Element {i} ist jetzt allein aktiv. Was zeigt das Display? (Enter = nichts) ")
        finally:
            with device_lock():
                wf.set_function(original)
    print("\nZuordnung:")
    for i, txt in result.items():
        print(f"  Element {i} (Byte {i + 1}): {txt or '-'}")
    labels = ops.load_function_labels()
    labels.update({i: t for i, t in result.items() if t})
    ops.save_function_labels(labels)
    print(f"Gespeichert in {ops.FUNC_LABELS_FILE} (die Oberfläche nutzt diese Namen).")


# --- Dateien ---------------------------------------------------------------
def cmd_files(args):
    with device_lock(), _open(args) as wf:
        names = wf.list_files(args.category)
        interval, sel = wf.get_selection(args.category)
        for i, n in enumerate(names, 1):
            mark = "▶" if i in sel else " "
            print(f"{mark} {i:2}  {n}")
        print(f"Wechselintervall: {interval} s, freier Speicher: {wf.free_kb()} KB")


def cmd_upload(args):
    from .media import convert, device_name
    name = args.name or device_name(args.file)
    if not name.endswith(".mkv"):
        name += ".mkv"
    print(f"Wandle {args.file} um …", flush=True)
    data = convert(args.file, args.fit)
    print(f"{len(data) / 1024:.0f} KB, lade als {name} hoch …", flush=True)

    def progress(i, n):
        print(f"\r  {100 * i // n} %", end="", flush=True)

    with device_lock(), _open(args) as wf:
        try:
            ops.upload_gif(wf, name, data, args.play, args.interval, progress)
        except (FileExistsError, OSError, KeyError) as e:
            raise SystemExit(str(e))
    print("\nFertig." + (" Wird abgespielt." if args.play else ""))


def cmd_delete(args):
    with device_lock(), _open(args) as wf:
        try:
            target = ops.delete_gif(wf, args.name)
        except KeyError as e:
            raise SystemExit(str(e))
    print(f"Gelöscht: {target}")


def cmd_play(args):
    with device_lock(), _open(args) as wf:
        names = wf.list_files("gif")
        try:
            sel = [ops.index_of(names, n) for n in args.names]
        except KeyError as e:
            raise SystemExit(str(e))
        ops.play_gifs(wf, sel, args.interval)
    print("Spielt ab: " + ", ".join(names[i - 1] for i in sel))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wfctl", description="Steuerung für die AORUS WATERFORCE X 360")
    ap.add_argument("--device", help="hidraw-Gerät, z. B. /dev/hidraw3 (sonst automatisch)")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Pumpe, Kühlmittel, Firmware, Display-Modus").set_defaults(func=cmd_status)

    p = sub.add_parser("mode", help="Display-Modus anzeigen oder setzen")
    p.add_argument("name", nargs="?", choices=list(P.MODES))
    p.set_defaults(func=cmd_mode)

    p = sub.add_parser("pump", help="Pumpenmodus setzen")
    p.add_argument("mode", choices=list(P.PUMP_MODES))
    p.set_defaults(func=cmd_pump)

    sub.add_parser("live", help="CPU-Werte einmal messen und anzeigen").set_defaults(func=cmd_live)

    p = sub.add_parser("daemon", help="CPU-Werte laufend ans Display schicken")
    p.add_argument("--interval", type=float, default=2.0)
    p.set_defaults(func=cmd_daemon)

    p = sub.add_parser("function", help="Anzeigen im Function-Modus")
    p.add_argument("action", choices=["show", "set", "probe"])
    p.add_argument("--on", type=int, nargs="+", metavar="N")
    p.add_argument("--off", type=int, nargs="+", metavar="N")
    p.add_argument("--interval", type=int, help="Wechselintervall in Sekunden")
    p.set_defaults(func=cmd_function)

    p = sub.add_parser("list", help="Dateien auf dem Gerät")
    p.add_argument("category", nargs="?", default="gif", choices=list(P.CATEGORIES))
    p.set_defaults(func=cmd_files)

    p = sub.add_parser("upload", help="GIF (oder Video) hochladen")
    p.add_argument("file")
    p.add_argument("--name", help="Dateiname auf dem Gerät (.mkv)")
    p.add_argument("--fit", choices=["crop", "pad"], default="crop",
                   help="crop = füllend beschneiden (wie Control Center), pad = ganz zeigen mit Rand")
    p.add_argument("--play", action="store_true", help="danach direkt abspielen")
    p.add_argument("--interval", type=int, default=5)
    p.set_defaults(func=cmd_upload)

    p = sub.add_parser("delete", help="GIF vom Gerät löschen")
    p.add_argument("name", help="Dateiname oder Nummer aus 'wfctl list'")
    p.set_defaults(func=cmd_delete)

    p = sub.add_parser("play", help="GIF(s) abspielen, mehrere im Wechsel")
    p.add_argument("names", nargs="+", help="Dateinamen oder Nummern")
    p.add_argument("--interval", type=int, default=5, help="Wechselintervall in Sekunden")
    p.set_defaults(func=cmd_play)

    args = ap.parse_args(argv)
    try:
        args.func(args)
    except DeviceNotFound as e:
        sys.exit(str(e))
    except PermissionError:
        sys.exit("Kein Zugriff auf das Gerät. udev-Regel installiert und Gerät neu eingesteckt/neu gestartet?")


if __name__ == "__main__":
    main()
