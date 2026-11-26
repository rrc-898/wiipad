"""Wiimote falso: crea con uinput los mismos dispositivos que hid-wiimote
(nombres, botones, ejes y rangos copiados de drivers/hid/hid-wiimote-modules.c),
para probar wiipad sin un mando real."""

import os
import threading
import time

from wiipad import codigos as C
from wiipad.linux_input import DispositivoVirtual

TECLAS_NUCLEO = [C.KEY_LEFT, C.KEY_RIGHT, C.KEY_UP, C.KEY_DOWN, C.KEY_NEXT, C.KEY_PREVIOUS,
                 C.BTN_1, C.BTN_2, C.BTN_A, C.BTN_B, C.BTN_MODE]
NOMBRE_A_CODIGO = {"IZQUIERDA": C.KEY_LEFT, "DERECHA": C.KEY_RIGHT, "ARRIBA": C.KEY_UP,
                   "ABAJO": C.KEY_DOWN, "MAS": C.KEY_NEXT, "MENOS": C.KEY_PREVIOUS,
                   "1": C.BTN_1, "2": C.BTN_2, "A": C.BTN_A, "B": C.BTN_B, "HOME": C.BTN_MODE}
ACEL = {C.ABS_RX: (-500, 500, 2, 4), C.ABS_RY: (-500, 500, 2, 4), C.ABS_RZ: (-500, 500, 2, 4)}


def _nombre(parte=""):
    base = os.environ.get("WIIPAD_NOMBRE_PRUEBAS") or "Nintendo Wii Remote"
    return f"{base} {parte}".strip()


class WiimoteSimulado:
    def __init__(self, n=1, nunchuk=False):
        self.phys = f"wiipad-sim/{n}"
        kw = dict(bus=0x05, vendor=0x057E, product=0x0306, phys=self.phys)
        self.nucleo = DispositivoVirtual(_nombre(), teclas=TECLAS_NUCLEO, ff=True, **kw)
        self.acel = DispositivoVirtual(_nombre("Accelerometer"), ejes=ACEL, **kw)
        ir = {}
        for i in range(4):
            ir[C.ABS_HAT0X + 2 * i] = (0, 1023, 2, 4)
            ir[C.ABS_HAT0Y + 2 * i] = (0, 767, 2, 4)
        self.ir = DispositivoVirtual(_nombre("IR"), ejes=ir, **kw)
        self.mp = DispositivoVirtual(_nombre("Motion Plus"), ejes={
            C.ABS_RX: (-16000, 16000, 4, 8), C.ABS_RY: (-16000, 16000, 4, 8),
            C.ABS_RZ: (-16000, 16000, 4, 8)}, **kw)
        self.nunchuk = None
        self._kw = kw
        if nunchuk:
            self.enchufar_nunchuk()
        self.vibracion = []           # historial de (instante, encendida)
        self._vivo = True
        self._hilo = threading.Thread(target=self._atender_ff, daemon=True)
        self._hilo.start()

    def _atender_ff(self):
        while self._vivo:
            try:
                for _ident, veces in self.nucleo.atender_ff():
                    self.vibracion.append((time.monotonic(), veces > 0))
            except OSError:
                return
            time.sleep(0.002)

    def enchufar_nunchuk(self):
        ejes = {C.ABS_HAT0X: (-120, 120, 2, 4), C.ABS_HAT0Y: (-120, 120, 2, 4), **ACEL}
        self.nunchuk = DispositivoVirtual(_nombre("Nunchuk"),
                                          teclas=[C.BTN_C, C.BTN_Z], ejes=ejes, **self._kw)

    def desenchufar_nunchuk(self):
        if self.nunchuk:
            self.nunchuk.cerrar()
            self.nunchuk = None

    @staticmethod
    def _mandar(disp, eventos):
        for t, c, v in eventos:
            disp.emitir(t, c, v)
        disp.sincronizar()

    def boton(self, nombre, valor):
        self._mandar(self.nucleo, [(C.EV_KEY, NOMBRE_A_CODIGO[nombre], valor)])

    def pulsar(self, nombre, espera=0.05):
        self.boton(nombre, 1)
        time.sleep(espera)
        self.boton(nombre, 0)

    def acelerar(self, x, y, z):
        self._mandar(self.acel, [(C.EV_ABS, C.ABS_RX, x), (C.EV_ABS, C.ABS_RY, y), (C.EV_ABS, C.ABS_RZ, z)])

    def puntos_ir(self, puntos):
        ev = []
        for i in range(4):
            x, y = puntos[i] if i < len(puntos) else (1023, 1023)
            ev += [(C.EV_ABS, C.ABS_HAT0X + 2 * i, x), (C.EV_ABS, C.ABS_HAT0Y + 2 * i, y)]
        self._mandar(self.ir, ev)

    def girar(self, yaw, roll, pitch):
        """Cuentas del kernel (≈167,56 por °/s): RX = yaw, RY = roll, RZ = pitch."""
        self._mandar(self.mp, [(C.EV_ABS, C.ABS_RX, yaw), (C.EV_ABS, C.ABS_RY, roll),
                               (C.EV_ABS, C.ABS_RZ, pitch)])

    def stick(self, x, y):
        self._mandar(self.nunchuk, [(C.EV_ABS, C.ABS_HAT0X, x), (C.EV_ABS, C.ABS_HAT0Y, y)])

    def boton_nunchuk(self, nombre, valor):
        self._mandar(self.nunchuk, [(C.EV_KEY, {"C": C.BTN_C, "Z": C.BTN_Z}[nombre], valor)])

    def cerrar(self):
        self._vivo = False
        for d in (self.nunchuk, self.mp, self.ir, self.acel, self.nucleo):
            if d:
                d.cerrar()
