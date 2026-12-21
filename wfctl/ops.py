"""Abläufe, die CLI und Oberfläche gemeinsam nutzen (nach dem Vorbild des Control Center)."""
from __future__ import annotations

import json
import os
import time

from . import protocol as P
from .device import Waterforce

CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "wfctl")
FUNC_LABELS_FILE = os.path.join(CONFIG_DIR, "function-labels.json")
SETTLE = 2.0  # Control Center wartet nach Upload/Löschen ~2 s


def index_of(names: list[str], name: str) -> int:
    """1-basierter Index per Dateiname, Name ohne .mkv oder Nummer."""
    for i, n in enumerate(names, 1):
        if n == name or n.rsplit(".", 1)[0] == name:
            return i
    if name.isdigit() and 1 <= int(name) <= len(names):
        return int(name)
    raise KeyError(f"Datei nicht gefunden: {name}")


def upload_gif(wf: Waterforce, name: str, data: bytes, play: bool = False, interval: int = 5,
               progress=None, sleep=time.sleep) -> list[str]:
    names = wf.list_files("gif")
    if name in names:
        raise FileExistsError(f"{name} gibt es schon auf dem Gerät.")
    if len(data) / 1024 > wf.free_kb():
        raise OSError("Nicht genug freier Speicher auf dem Gerät.")
    wf.upload(name, data, progress)
    sleep(SETTLE)
    names = wf.list_files("gif")
    wf.set_file_order("gif", len(names))
    if play:
        wf.set_selection("gif", interval, [index_of(names, name)])
        wf.set_mode(P.MODES["gif"])
    return names


def delete_gif(wf: Waterforce, name: str, sleep=time.sleep) -> str:
    names = wf.list_files("gif")
    idx = index_of(names, name)
    target = names[idx - 1]
    interval, sel = wf.get_selection("gif")
    wf.delete(target)
    sleep(SETTLE)
    names = wf.list_files("gif")
    wf.set_file_order("gif", len(names))
    new_sel = [s - (1 if s > idx else 0) for s in sel if s != idx] or ([1] if names else [])
    if new_sel:
        wf.set_selection("gif", interval or 5, new_sel)
    return target


def play_gifs(wf: Waterforce, indices: list[int], interval: int) -> None:
    wf.set_selection("gif", interval, indices)
    wf.set_mode(P.MODES["gif"])


def load_function_labels() -> dict[int, str]:
    labels = {4: "CPU Model"}
    try:
        with open(FUNC_LABELS_FILE) as f:
            labels.update({int(k): v for k, v in json.load(f).items() if v})
    except (OSError, ValueError):
        pass
    return labels


def save_function_labels(labels: dict[int, str]) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(FUNC_LABELS_FILE, "w") as f:
        json.dump({str(k): v for k, v in labels.items() if v}, f, indent=1, ensure_ascii=False)
