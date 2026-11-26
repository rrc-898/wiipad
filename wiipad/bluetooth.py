"""Emparejar y gestionar Wiimotes con BlueZ (vía bluetoothctl).

El Wiimote no admite emparejamiento seguro (SSP): usa el PIN «antiguo», que
es la dirección Bluetooth del ordenador escrita al revés en binario. BlueZ
lo calcula solo gracias a su plugin «wiimote», pero SOLO funciona si el mando
entra en modo visible con el botón rojo SYNC (bajo la tapa de las pilas).
Con 1+2 el mando entra en modo «invitado»: no se puede vincular y BlueZ, por
defecto (ClassicBondedOnly=true), rechaza la conexión.

Vinculado con SYNC, el Wiimote recuerda el ordenador: luego basta pulsar
cualquier botón para que se reconecte solo.
"""

import re
import shutil
import subprocess
import time

from . import descubrir

NOMBRES = ("Nintendo RVL-CNT-01", "Nintendo RVL-WBC-01")
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|\x01|\x02")


def _ouis_nintendo():
    """Prefijos de dirección (OUI) asignados a Nintendo, según hwdata.

    Durante la búsqueda el Wiimote a veces aparece SIN nombre (solo
    «B8-AE-6E-…») hasta que BlueZ lo resuelve; así se le reconoce igual."""
    ouis = set()
    for ruta in ("/usr/share/hwdata/oui.txt", "/usr/share/ieee-data/oui.txt"):
        try:
            with open(ruta, errors="replace") as f:
                for linea in f:
                    if "(hex)" in linea and "Nintendo" in linea:
                        ouis.add(linea.split()[0].replace("-", ":").upper())
        except OSError:
            continue
        if ouis:
            break
    return ouis


OUIS = _ouis_nintendo()


def _btctl(*args, timeout=25):
    try:
        r = subprocess.run(["bluetoothctl", *args], capture_output=True, text=True, timeout=timeout)
        return _ANSI.sub("", r.stdout + r.stderr)
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        return _ANSI.sub("", out.decode(errors="replace") if isinstance(out, bytes) else out)


def info(mac):
    texto = _btctl("info", mac)
    return {k: v.strip() for k, v in re.findall(r"^\s*(\w+): (.*)$", texto, re.M)}


def es_wiimote(mac, nombre):
    return nombre.startswith(NOMBRES) or mac.upper()[:8] in OUIS


def listar():
    """[{mac, nombre, conectado, vinculado, de_confianza}] de los Wiimotes que BlueZ conoce."""
    out = []
    for linea in _btctl("devices").splitlines():
        m = re.match(r"Device ([0-9A-F:]{17}) (.+)", linea.strip())
        if m and es_wiimote(m.group(1), m.group(2)):
            i = info(m.group(1))
            out.append({"mac": m.group(1), "nombre": i.get("Name", m.group(2)),
                        "conectado": i.get("Connected") == "yes",
                        "vinculado": i.get("Paired") == "yes",
                        "de_confianza": i.get("Trusted") == "yes"})
    return out


def estado_adaptador():
    """(hay_adaptador, encendido, servicio_activo)"""
    activo = subprocess.run(["systemctl", "is-active", "--quiet", "bluetooth"]).returncode == 0
    if not shutil.which("bluetoothctl") or not activo:
        return False, False, activo
    show = _btctl("show", timeout=5)
    return "Controller" in show, "Powered: yes" in show, activo


def desconectar(mac):
    return "Successful" in _btctl("disconnect", mac)


def olvidar(mac):
    return "removed" in _btctl("remove", mac).lower()


def conectar(segundos=40, log=print, cancelado=lambda: False):
    """Busca un Wiimote en modo visible, lo vincula, lo marca de confianza y lo
    conecta. Devuelve la MAC si el kernel lo ha registrado, o None."""
    if not shutil.which("bluetoothctl"):
        log("No encuentro bluetoothctl (paquete bluez).")
        return None
    if subprocess.run(["systemctl", "is-active", "--quiet", "bluetooth"]).returncode != 0:
        log("El servicio bluetooth no está activo:  sudo systemctl enable --now bluetooth")
        return None
    _btctl("power", "on")
    _btctl("pairable", "on")
    antes = {w["mac"] for w in listar()}

    log("Pulsa el botón rojo SYNC (bajo la tapa de las pilas): los 4 LEDs parpadean.")
    log(f"Buscando durante {segundos} s…")
    escaneo = subprocess.Popen(["bluetoothctl", "--timeout", str(segundos), "scan", "on"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mac = None
    fin = time.monotonic() + segundos
    try:
        while time.monotonic() < fin and mac is None:
            if cancelado():
                log("Búsqueda cancelada.")
                return None
            time.sleep(1)
            for linea in _btctl("devices").splitlines():
                m = re.match(r"Device ([0-9A-F:]{17}) (.+)", linea.strip())
                if not m or not es_wiimote(m.group(1), m.group(2)):
                    continue
                i = info(m.group(1))
                # uno nuevo, o uno ya conocido que se está anunciando ahora (tiene RSSI)
                if m.group(1) not in antes or "RSSI" in i:
                    mac = m.group(1)
                    log(f"Encontrado: {i.get('Name', m.group(2))} [{mac}]")
                    break
    finally:
        escaneo.terminate()
    if mac is None:
        log("No apareció ningún Wiimote. Vuelve a intentarlo con los LEDs parpadeando "
            "(el modo visible dura unos 20 s).")
        return None

    if info(mac).get("Paired") != "yes":
        log("Vinculando (BlueZ calcula el PIN solo)…")
        salida = _btctl("pair", mac)
        if "Pairing successful" not in salida and "AlreadyExists" not in salida:
            ultima = (salida.strip().splitlines() or ["(sin salida)"])[-1]
            log(f"La vinculación falló: {ultima}")
            log("Si usaste 1+2, prueba con el botón rojo SYNC. Si aun así falla, "
                "`./instalar.sh --sin-vincular` permite conectar sin vincular.")
    _btctl("trust", mac)
    log("Conectando…")
    salida = _btctl("connect", mac)
    for _ in range(15):
        if any(w.ident.upper() == mac.upper() for w in descubrir.buscar().values()):
            log("¡Conectado! El kernel (hid-wiimote) ya lo ha reconocido.")
            log("La próxima vez basta con pulsar cualquier botón del mando.")
            return mac
        time.sleep(1)
    log("BlueZ dice: " + (salida.strip().splitlines() or ["?"])[-1])
    log("El driver hid-wiimote no lo ha registrado. Mira `journalctl -k | grep -i wiimote`.")
    return None
