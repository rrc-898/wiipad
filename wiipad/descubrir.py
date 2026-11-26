"""Encuentra los Wiimotes que ha creado el driver hid-wiimote del kernel.

Cada Wiimote aparece como varios /dev/input/eventN que cuelgan del mismo
dispositivo HID (0005:057E:0306.XXXX):

    "Nintendo Wii Remote"                     botones (+ vibración)
    "Nintendo Wii Remote Accelerometer"       ABS_RX/RY/RZ, ±500, 0 = reposo
    "Nintendo Wii Remote IR"                  4 puntos ABS_HAT0X..HAT3Y, 1023 = no visto
    "Nintendo Wii Remote Nunchuk"             BTN_C/Z, stick HAT0X/Y ±120, acelerómetro
    "Nintendo Wii Remote Classic Controller"  mando clásico
    "Nintendo Wii Remote Motion Plus"         giroscopio ±16000

En sysfs, bajo el dispositivo HID, también están los LEDs
(<hid>:blue:p0..p3), la batería (power_supply/wiimote_battery_<hid>) y los
ficheros 'extension' y 'devtype'.
"""

import glob
import os
import re
import time

# nombre del dispositivo HID: bus:vendor:producto.instancia (bus 0005 = Bluetooth)
_HID = re.compile(r"^[0-9A-F]{4}:[0-9A-F]{4}:[0-9A-F]{4}\.[0-9A-F]{4}$", re.I)

# Las pruebas crean sus mandos simulados con otro nombre (WIIPAD_NOMBRE_PRUEBAS),
# para que un servicio wiipad que esté funcionando a la vez no los vea.
PREFIJO = os.environ.get("WIIPAD_NOMBRE_PRUEBAS") or "Nintendo Wii Remote"

# Leer la batería NO es leer un fichero: hid-wiimote le pide el estado al mando
# por Bluetooth y espera la respuesta (~80 ms). Se guarda 30 s por dispositivo.
_CACHE_BATERIA = {}
VIDA_CACHE_BATERIA = 30.0

PARTES = {
    "": "nucleo",
    "Accelerometer": "acelerometro",
    "IR": "ir",
    "Nunchuk": "nunchuk",
    "Classic Controller": "clasico",
    "Motion Plus": "motionplus",
    "Balance Board": "balanceboard",
    "Pro Controller": "pro",
    "Drums": "bateria",
    "Guitar": "guitarra",
    "Turntable": "tocadiscos",
}


def _leer(ruta, defecto=""):
    try:
        with open(ruta) as f:
            return f.read().strip()
    except OSError:
        return defecto


class WiimoteEncontrado:
    def __init__(self, ident, hid):
        self.ident = ident      # MAC del mando (o phys si es simulado)
        self.hid = hid          # ruta sysfs del dispositivo HID, None si simulado
        self.partes = {}        # nombre de parte -> /dev/input/eventN

    # --- sysfs ---
    def bateria(self):
        if not self.hid:
            return None
        ahora = time.monotonic()
        guardada = _CACHE_BATERIA.get(self.hid)
        if guardada and ahora - guardada[0] < VIDA_CACHE_BATERIA:
            return guardada[1]
        valor = None
        for cap in glob.glob(f"{self.hid}/power_supply/*/capacity"):
            v = _leer(cap)
            if v.isdigit():
                valor = int(v)
                break
        _CACHE_BATERIA[self.hid] = (ahora, valor)
        return valor

    def extension(self):
        return _leer(f"{self.hid}/extension", "?") if self.hid else "simulado"

    def modelo(self):
        return _leer(f"{self.hid}/devtype", "?") if self.hid else "simulado"

    def rutas_leds(self):
        if not self.hid:
            return []
        base = os.path.basename(self.hid)
        return [f"{self.hid}/leds/{base}:blue:p{i}/brightness" for i in range(4)]


def buscar():
    """Devuelve {ident: WiimoteEncontrado} con los Wiimotes conectados ahora."""
    encontrados = {}
    for evento in glob.glob("/sys/class/input/event*"):
        nombre = _leer(f"{evento}/device/name")
        if not nombre.startswith(PREFIJO):
            continue
        parte = PARTES.get(nombre[len(PREFIJO):].strip())
        if parte is None:
            continue
        padre = os.path.realpath(f"{evento}/device/device") \
            if os.path.exists(f"{evento}/device/device") else None
        # Un mando real cuelga de su dispositivo HID. Ojo: BlueZ lo crea con UHID,
        # así que la ruta es /devices/virtual/misc/uhid/0005:057E:0330.XXXX
        # (no vale distinguir por "/virtual/").
        if padre and _HID.match(os.path.basename(padre)):
            uevent = _leer(f"{padre}/uevent")
            uniq = next((l.split("=", 1)[1] for l in uevent.splitlines()
                         if l.startswith("HID_UNIQ=")), "")
            ident, hid = uniq or os.path.basename(padre), padre
        else:  # creado con uinput (simulador): se agrupa por phys
            ident, hid = _leer(f"{evento}/device/phys") or evento, None
        if bool(hid) == bool(os.environ.get("WIIPAD_SOLO_SIMULADOS")):
            # el servicio de verdad ignora los mandos simulados de las pruebas, y las
            # pruebas no tocan un Wiimote real que esté conectado
            continue
        w = encontrados.setdefault(ident, WiimoteEncontrado(ident, hid))
        w.partes[parte] = f"/dev/input/{os.path.basename(evento)}"
    return encontrados
