# wfctl – AORUS WATERFORCE X 360 unter Linux

Steuert das Display der GIGABYTE AORUS WATERFORCE X 240/280/360 (USB `1044:7a4d`) ohne das Gigabyte Control Center:

- Display-Modus wählen (Enthusiast 1–5, Function, Text, Bild, GIF, Video, Chibi, Carousel)
- eigene GIFs hochladen, löschen, abspielen (auch mehrere im Wechsel)
- Live-CPU-Werte ans Display senden (Temperatur, Takt, Kerne/Threads, Last, Leistung)
- Pumpenmodus Balanced/Turbo, Pumpendrehzahl und Kühlmitteltemperatur auslesen

Das Protokoll stammt aus USB-Mitschnitten des Control Center. Die Upload-Pakete sind byte-genau mit dem Mitschnitt geprüft.

## Installation (Arch)

```sh
sudo pacman -S --needed base-devel
cd waterforce-ctl
makepkg -si
sudo systemctl enable --now wfctl-sensord
```

Danach das Gerät einmal neu verbinden oder neu starten, damit die udev-Regel greift. `wfctl` läuft dann ohne `sudo`.

Pumpe und Kühlmittel zeigt auch der Kerneltreiber `gigabyte_waterforce` an: `sensors` (Paket `lm_sensors`).

## Oberfläche

Im Startmenü unter **AORUS WATERFORCE** (oder `wfctl-gui` im Terminal):

- **Status & Pumpe**: Pumpendrehzahl, Pumpenleistung, Kühlmitteltemperatur (alle 2 s), Pumpenmodus, ob der Live-Werte-Dienst läuft
- **Display**: Modus wählen, Werte im Function-Modus an/aus, Wechselintervall
- **GIFs**: Dateien auf dem Gerät, Haken = wird abgespielt (mehrere im Wechsel), Hochladen per Knopf oder Drag & Drop aus Dolphin, Löschen

Die Namen der Function-Elemente kommen aus `wfctl function probe`, gespeichert in `~/.config/wfctl/function-labels.json`.

## Befehle

```sh
wfctl status                     # Pumpe, Kühlmittel, Firmware, aktueller Modus
wfctl mode gif                   # Modus setzen (ohne Name: aktuellen anzeigen)
wfctl pump turbo                 # oder: balanced

wfctl list                       # GIFs auf dem Gerät (▶ = wird abgespielt)
wfctl upload katze.gif --play    # umwandeln, hochladen, sofort abspielen
wfctl upload breit.gif --fit pad # ganzes Bild mit schwarzem Rand statt beschneiden
wfctl play 1 katze --interval 5  # mehrere GIFs im Wechsel, alle 5 s
wfctl delete katze               # Name oder Nummer aus 'wfctl list'

wfctl live                       # CPU-Werte einmal messen und anzeigen
wfctl function show              # Anzeigen im Function-Modus
wfctl function set --on 1 4 --off 2 --interval 5
wfctl function probe             # Elemente einzeln testen und Zuordnung notieren
```

`wfctl list image` und `wfctl list video` zeigen Bilder und Videos an. Hochladen geht im Moment nur für GIFs.

## Hinweise

- Das Display misst die CPU nicht selbst. Ohne `wfctl-sensord` zeigt es im Function-Modus keine aktuellen Werte.
- Die CPU-Leistung (Watt) braucht Root-Rechte. Der Dienst läuft deshalb als root, `wfctl live` als normaler Benutzer zeigt 0 W.
- Function-Modus: Element 4 ist sicher „CPU Model“. Die anderen Zuordnungen bitte mit `wfctl function probe` herausfinden.
- Dienst und `wfctl` sperren das Gerät gegenseitig über `/run/lock/wfctl.lock`, damit ein Upload nicht unterbrochen wird.

## Tests

```sh
python -m unittest discover -s tests -t .
```
