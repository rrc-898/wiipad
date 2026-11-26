#!/usr/bin/env python3
"""Configura Dolphin (flatpak) para jugar a juegos de Wii con el Wiimote.

    python3 dolphin/configurar_dolphin.py [--modo giroscopio|real] [--juegos CARPETA]

Modos:
  giroscopio (por defecto)  Wiimote + Nunchuk EMULADOS en Dolphin, alimentados por
                            wiipad por DSU: botones, Nunchuk y acelerómetro reales,
                            y el PUNTERO con el giroscopio del Motion Plus (no hace
                            falta barra de sensores). HOME + 1 recentra el puntero.
  real                      «Wii Remote real»: el juego habla directamente con el
                            mando (necesita barra de sensores para apuntar).

Se puede ejecutar las veces que haga falta: solo toca las claves de abajo (y, en
modo giroscopio, la sección [Wiimote1] entera). Antes guarda una copia
(config/dolphin-emu-copia-AAAAMMDD-HHMM). Con Dolphin CERRADO: al salir reescribe
sus ficheros.
"""

import argparse
import configparser
import os
import shutil
import sys
import time

CONFIG = os.path.expanduser("~/.var/app/org.DolphinEmu.dolphin-emu/config/dolphin-emu")
JUEGOS = os.path.expanduser("~/00-Jocs/ROMS")
SERVIDOR_DSU = "wiipad:127.0.0.1:26760;"

COMUNES = {
    "Dolphin.ini": {
        "General": {"ISOPaths": "1", "RecursiveISOPaths": "True"},
        "Core": {
            # El altavoz del mando por Bluetooth suena entrecortado: los sonidos
            # del Wiimote salen por los altavoces del PC.
            "WiimoteEnableSpeaker": "False",
            "GFXBackend": "Vulkan",
            "CPUThread": "True",
        },
        "BluetoothPassthrough": {"Enabled": "False"},
        "Interface": {"ConfirmStop": "False"},
    },
    "GFX.ini": {
        "Settings": {
            "InternalResolution": "2",         # 2× nativa (1280×1056); sube a 3 si va sobrado
            "ShaderCompilationMode": "2",      # asíncrono con ubershaders: sin tirones con efectos nuevos
            "WaitForShadersBeforeStarting": "True",
        },
        "Hardware": {"VSync": "True"},
    },
    "Logger.ini": {
        # Registro del Wiimote y de los mandos en Logs/dolphin.log, para diagnosticar
        "Logs": {"Wiimote": "True", "CI": "True"},
        "Options": {"WriteToFile": "True", "Verbosity": "4"},
    },
}

# Lo que manda wiipad por DSU (wiipad/dsu.py, BOTON_DSU) → controles del Wiimote emulado
WIIMOTE_GIROSCOPIO = {
    "Device": "DSUClient/0/wiipad",
    "Buttons/A": "`Cross`",
    "Buttons/B": "`R2`",
    "Buttons/1": "`Square`",
    "Buttons/2": "`Triangle`",
    "Buttons/-": "`Share`",
    "Buttons/+": "`Options`",
    "Buttons/Home": "`PS`",
    "D-Pad/Up": "`Pad N`",
    "D-Pad/Down": "`Pad S`",
    "D-Pad/Left": "`Pad W`",
    "D-Pad/Right": "`Pad E`",
    # Puntero con el giroscopio. Total Yaw limita el giro horizontal: si el puntero
    # se va de lado, al llevar el mando al borde se recoloca solo.
    "IMUIR/Enabled": "True",
    "IMUIR/Recenter": "`Circle`",            # HOME + 1 en el Wiimote
    "IMUAccelerometer/Up": "`Accel Up`",
    "IMUAccelerometer/Down": "`Accel Down`",
    "IMUAccelerometer/Left": "`Accel Left`",
    "IMUAccelerometer/Right": "`Accel Right`",
    "IMUAccelerometer/Forward": "`Accel Forward`",
    "IMUAccelerometer/Backward": "`Accel Backward`",
    "IMUGyroscope/Pitch Up": "`Gyro Pitch Up`",
    "IMUGyroscope/Pitch Down": "`Gyro Pitch Down`",
    "IMUGyroscope/Roll Left": "`Gyro Roll Left`",
    "IMUGyroscope/Roll Right": "`Gyro Roll Right`",
    "IMUGyroscope/Yaw Left": "`Gyro Yaw Left`",
    "IMUGyroscope/Yaw Right": "`Gyro Yaw Right`",
    # wiipad ya resta el sesgo (en reposo queda en ±0,3 °/s): basta 1 °/s de zona muerta
    # en vez de 2, así los movimientos lentos de puntería también cuentan
    "IMUGyroscope/Dead Zone": "1.0",
    "Extension": "Nunchuk",
    "Nunchuk/Buttons/C": "`L1`",
    "Nunchuk/Buttons/Z": "`L2`",
    "Nunchuk/Stick/Up": "`Left Y+`",
    "Nunchuk/Stick/Down": "`Left Y-`",
    "Nunchuk/Stick/Left": "`Left X-`",
    "Nunchuk/Stick/Right": "`Left X+`",
    # agitar el Nunchuk (wiipad lo detecta con su acelerómetro)
    "Nunchuk/Shake/X": "`Touch Button`",
    "Nunchuk/Shake/Y": "`Touch Button`",
    "Nunchuk/Shake/Z": "`Touch Button`",
    "Source": "1",
}


def _abrir(fichero):
    ini = configparser.ConfigParser(interpolation=None, strict=False)
    ini.optionxform = str          # Dolphin distingue mayúsculas
    ini.read(os.path.join(CONFIG, fichero))
    return ini


def _guardar(ini, fichero):
    with open(os.path.join(CONFIG, fichero), "w") as f:
        ini.write(f)


def _aplicar(fichero, secciones):
    ini = _abrir(fichero)
    for seccion, claves in secciones.items():
        if not ini.has_section(seccion):
            ini.add_section(seccion)
        for clave, valor in claves.items():
            ini.set(seccion, clave, valor)
    _guardar(ini, fichero)


def configurar(modo, juegos, silencioso=False):
    di = print if not silencioso else (lambda *_: None)
    if not os.path.isdir(CONFIG):
        sys.exit(f"No encuentro {CONFIG}: abre Dolphin una vez y vuelve a intentarlo.")
    copia = f"{CONFIG}-copia-{time.strftime('%Y%m%d-%H%M')}"
    if not any(n.startswith("dolphin-emu-copia-") for n in os.listdir(os.path.dirname(CONFIG))):
        shutil.copytree(CONFIG, copia)
        di(f"copia de seguridad: {copia}")

    comunes = {f: {s: dict(c) for s, c in secs.items()} for f, secs in COMUNES.items()}
    comunes["Dolphin.ini"]["General"]["ISOPath0"] = juegos
    # el escaneo de mandos reales solo hace falta en modo real
    comunes["Dolphin.ini"]["Core"]["WiimoteContinuousScanning"] = "True" if modo == "real" else "False"
    for fichero, secciones in comunes.items():
        _aplicar(fichero, secciones)

    wm = _abrir("WiimoteNew.ini")
    if modo == "giroscopio":
        if wm.has_section("Wiimote1"):
            wm.remove_section("Wiimote1")
        wm.add_section("Wiimote1")
        for clave, valor in WIIMOTE_GIROSCOPIO.items():
            wm.set("Wiimote1", clave, valor)
    else:
        if not wm.has_section("Wiimote1"):
            wm.add_section("Wiimote1")
        wm.set("Wiimote1", "Source", "2")
    for otro in ("Wiimote2", "Wiimote3", "Wiimote4", "BalanceBoard"):
        if not wm.has_section(otro):
            wm.add_section(otro)
        wm.set(otro, "Source", "0")
    # El orden de las secciones importa poco a Dolphin, pero Wiimote1 primero es más legible
    orden = ["Wiimote1", "Wiimote2", "Wiimote3", "Wiimote4", "BalanceBoard"]
    nuevo = configparser.ConfigParser(interpolation=None, strict=False)
    nuevo.optionxform = str
    for sec in orden + [s for s in wm.sections() if s not in orden]:
        nuevo[sec] = dict(wm[sec])
    _guardar(nuevo, "WiimoteNew.ini")

    dsu = _abrir("DSUClient.ini")
    if not dsu.has_section("Server"):
        dsu.add_section("Server")
    entradas = dsu.get("Server", "Entries", fallback="")
    if SERVIDOR_DSU not in entradas:
        entradas += SERVIDOR_DSU
    dsu.set("Server", "Entries", entradas)
    dsu.set("Server", "Enabled", "True")
    _guardar(dsu, "DSUClient.ini")
    di(f"Dolphin configurado en modo «{modo}» (juegos en {juegos})")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--modo", choices=["giroscopio", "real"], default="giroscopio")
    ap.add_argument("--juegos", default=JUEGOS)
    ap.add_argument("-q", "--silencioso", action="store_true")
    a = ap.parse_args()
    configurar(a.modo, os.path.abspath(os.path.expanduser(a.juegos)), a.silencioso)


if __name__ == "__main__":
    main()
