"""Asistente de calibración: mide en tu mando hacia dónde crece cada eje.

El signo de los ejes del acelerómetro y de la cámara IR depende de cómo
están montados los chips, así que en vez de suponerlo se mide: se te pide
una postura, pulsas A, y se guarda la lectura.
"""

import contextlib
import select
import subprocess

from . import descubrir
from .mando import Mando
from .perfiles import FICHERO_CALIBRACION, cargar_calibracion, guardar_calibracion


@contextlib.contextmanager
def servicio_pausado():
    """Para el servicio wiipad mientras dura el bloque: si no, tiene el
    Wiimote agarrado (EVIOCGRAB) y aquí no llegaría ningún evento."""
    activo = subprocess.run(["systemctl", "--user", "is-active", "--quiet", "wiipad"],
                            stderr=subprocess.DEVNULL).returncode == 0
    if activo:
        print("(pauso el servicio wiipad mientras tanto)")
        subprocess.run(["systemctl", "--user", "stop", "wiipad"])
    try:
        yield
    finally:
        if activo:
            subprocess.run(["systemctl", "--user", "start", "wiipad"])
            print("(servicio wiipad reanudado)")


class _Lector:
    def __init__(self, config):
        enc = next((w for w in descubrir.buscar().values() if "nucleo" in w.partes), None)
        if not enc:
            raise SystemExit("No hay ningún Wiimote conectado (usa `wiipad conectar`).")
        cfg = dict(config, leds=False)
        self.m = Mando(1, enc.ident, cfg, cargar_calibracion(), salidas=False,
                       agarrar=False, log=lambda *_: None)
        self.m.sincronizar_partes(enc)

    def esperar(self, texto, boton="A", valido=lambda m: True):
        """Bombea eventos hasta que se pulse `boton` (o B para saltar)."""
        print(f"\n▶ {texto}\n  (pulsa {boton}{' — B para saltar' if boton != 'B' else ''})")
        while True:
            antes = set(self.m.botones)
            fds = {d.fd: p for p, d in self.m.partes.items()}
            listos, _, _ = select.select(list(fds), [], [], 0.05)
            for fd in listos:
                self.m.leer(fds[fd])
            self.m.tick()
            nuevos = self.m.botones - antes
            if "B" in nuevos and boton != "B":
                return False
            if boton in nuevos:
                if valido(self.m):
                    self.m.vibrar_aviso(0.08)
                    return True
                print("  (no veo lo que necesito; inténtalo otra vez)")


# (clave, sección, instrucción, qué se captura). Si se salta un paso, se salta
# también el que depende de él.
PASOS = [
    ("volante_0", "Volante", "Mando en horizontal (cruceta a la izquierda), recto y quieto", "angulos"),
    ("volante_1", "Volante", "Gíralo hacia la DERECHA como un volante (~45°)", "angulos"),
    ("vertical_0", "Inclinación", "Mando en vertical apuntando a la pantalla, recto y quieto", "angulos"),
    ("vertical_arriba", "Inclinación", "Levanta la PUNTA hacia arriba (~40°)", "angulos"),
    ("vertical_derecha", "Inclinación", "Vuelve al centro y gira la muñeca a la DERECHA (~40°)", "angulos"),
    ("ir_1", "Puntero IR", "Apunta a la esquina SUPERIOR IZQUIERDA de la pantalla", "ir"),
    ("ir_2", "Puntero IR", "Apunta a la esquina INFERIOR DERECHA de la pantalla", "ir"),
]


def calcular(capturas, cal):
    """Aplica a `cal` lo que se pueda deducir de las capturas.

    capturas: {clave: (cabeceo, alabeo)} para los pasos de ángulos y
    {clave: (x, y)} crudos para los del IR. Devuelve los mensajes del resultado."""
    msj = []
    c = capturas
    if "volante_0" in c and "volante_1" in c:
        c0, c1 = c["volante_0"][0], c["volante_1"][0]
        if abs(c1 - c0) > 10:
            cal["volante_cero"], cal["volante_signo"] = c0, 1 if c1 > c0 else -1
            msj.append(f"Volante: centro {c0:+.1f}°, girar a la derecha da {c1 - c0:+.1f}°")
        else:
            msj.append("Volante: apenas cambió el ángulo; se queda como estaba")
    if "vertical_0" in c:
        p0, r0 = c["vertical_0"]
        if "vertical_arriba" in c:
            p1 = c["vertical_arriba"][0]
            if abs(p1 - p0) > 10:
                cal["cabeceo_cero"], cal["cabeceo_signo"] = p0, 1 if p1 > p0 else -1
                msj.append(f"Punta arriba: {p1 - p0:+.1f}° (signo {cal['cabeceo_signo']:+d})")
            else:
                msj.append("Punta arriba: apenas cambió; se queda como estaba")
        if "vertical_derecha" in c:
            r1 = c["vertical_derecha"][1]
            if abs(r1 - r0) > 10:
                cal["alabeo_cero"], cal["alabeo_signo"] = r0, 1 if r1 > r0 else -1
                msj.append(f"Muñeca a la derecha: {r1 - r0:+.1f}° (signo {cal['alabeo_signo']:+d})")
            else:
                msj.append("Muñeca: apenas cambió; se queda como estaba")
    if "ir_1" in c and "ir_2" in c:
        (x1, y1), (x2, y2) = c["ir_1"], c["ir_2"]
        if abs(x2 - x1) > 50 and abs(y2 - y1) > 50:
            cal.update(ir_x1=x1, ir_y1=y1, ir_x2=x2, ir_y2=y2)
            msj.append(f"Puntero IR: x {x1:.0f}→{x2:.0f}, y {y1:.0f}→{y2:.0f}")
        else:
            msj.append("Puntero IR: las dos esquinas salieron demasiado juntas; no se guarda")
    return msj


def asistente(config):
    with servicio_pausado():
        lector = _Lector(config)
        m = lector.m
        capturas = {}
        seccion = None
        for clave, sec, texto, tipo in PASOS:
            if tipo == "ir" and "ir" not in m.partes:
                continue
            if clave in ("volante_1", "vertical_arriba", "ir_2") and \
                    {"volante_1": "volante_0", "vertical_arriba": "vertical_0", "ir_2": "ir_1"}[clave] not in capturas:
                continue
            if clave == "vertical_derecha" and "vertical_0" not in capturas:
                continue
            if sec != seccion:
                print(f"\n== {sec} ==")
                seccion = sec
            valido = (lambda mm: mm.ir_crudo() is not None) if tipo == "ir" else (lambda mm: True)
            if lector.esperar(texto, valido=valido):
                capturas[clave] = m.ir_crudo() if tipo == "ir" else m.angulos()
        cal = cargar_calibracion()
        print()
        for linea in calcular(capturas, cal):
            print("  " + linea)
        guardar_calibracion(cal)
        print(f"\nGuardado en {FICHERO_CALIBRACION}")
        m.cerrar()
