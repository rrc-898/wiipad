"""Que un movimiento sin querer no cuente como «agitar».

Dos piezas:

DetectorAgitar — para los gestos que detecta wiipad (agitar el Wiimote o el
Nunchuk en perfiles de PC, y el Nunchuk en Dolphin). Un agitado de verdad es un
VAIVÉN: un tirón y su frenazo en sentido contrario en menos de ~0,35 s, los dos
fuertes. Un movimiento sin querer suele ser un solo empujón, y más suave. Se mide
sobre la aceleración de la MANO (quitando la gravedad), no sobre el total, así que
inclinar el mando tampoco cuenta.

FiltroAcelWii — para el acelerómetro que se le pasa a Dolphin (ahí decide el
juego, con sus propios umbrales). Separa la gravedad del movimiento de la mano y,
si ese movimiento es pequeño, el juego solo ve la gravedad: inclinar sigue
funcionando igual y los agitados o mandobles de verdad pasan enteros. La gravedad
se sigue con el giroscopio (da/dt = a × ω, el convenio de Dolphin, comprobado con
el mando real), así que una inclinación rápida no se confunde con un empujón.
"""

import math

G = 104.0           # cuentas del acelerómetro del Wiimote por g (nominal)
G_NUNCHUK = 204.0   # el Nunchuk lleva otro chip: (0xB3 − 0x80) << 2 en su calibración típica


def _norma(v):
    return math.sqrt(sum(x * x for x in v))


class _Gravedad:
    """Estimación de la gravedad en ejes del aparato: gira con el giroscopio (si lo
    hay) y se corrige poco a poco hacia el acelerómetro cuando no hay movimiento
    fuerte. También mide cuántas cuentas vale 1 g en ESTE aparato («escala»): el
    Wiimote da ~104 y el Nunchuk, que lleva otro chip, ~204."""

    def __init__(self, g_nominal=G, tau=0.4, congelar_g=0.5):
        self.tau = tau
        self.congelar_g = congelar_g
        self.escala = float(g_nominal)
        self.g = None
        self.t = None
        self.desde_lejos = None

    def actualizar(self, t, acel, omega=None):
        mag = _norma(acel)
        if self.g is None:
            if 0.5 * self.escala < mag < 1.5 * self.escala:   # primera lectura válida
                self.g, self.t, self.escala = list(acel), t, mag
            return self.g
        dt = max(0.0, min(0.1, t - self.t))
        self.t = t
        if omega is not None and dt:
            n0 = _norma(self.g)
            gx, gy, gz = self.g
            wx, wy, wz = omega
            cruz = (gy * wz - gz * wy, gz * wx - gx * wz, gx * wy - gy * wx)   # g × ω
            self.g = [x + c * dt for x, c in zip(self.g, cruz)]
            n1 = _norma(self.g)
            if n1:
                self.g = [x * n0 / n1 for x in self.g]   # girar no cambia el tamaño
        diferencia = _norma([a - b for a, b in zip(acel, self.g)])
        lejos = diferencia > self.congelar_g * self.escala
        if not lejos:
            k = min(1.0, dt / self.tau) if dt else 0.0
            self.g = [x + k * (a - x) for x, a in zip(self.g, acel)]
            self.desde_lejos = None
            if dt and diferencia < 0.08 * self.escala:
                # quieto de verdad: |a| es 1 g y se afina la escala muy despacio (en
                # movimiento no: la aceleración de la mano siempre suma y la inflaría)
                self.escala += min(1.0, dt / 5.0) * (mag - self.escala)
        else:
            # durante un movimiento fuerte no se corrige (sería corregir hacia la
            # mano)… salvo que dure tanto que la estimación esté claramente mal
            self.desde_lejos = self.desde_lejos or t
            if t - self.desde_lejos > 0.8 and 0.7 * self.escala < mag < 1.3 * self.escala:
                self.g, self.desde_lejos = list(acel), None
        n = _norma(self.g)
        if n:   # la gravedad mide 1 g: el movimiento de la mano no le cambia el tamaño
            self.g = [x * self.escala / n for x in self.g]
        return self.g


class DetectorAgitar:
    def __init__(self, umbral_g=1.6, ventana=0.35, refractario=0.4, g_nominal=G):
        self.umbral_g = umbral_g        # aceleración de la mano (sin gravedad) de cada pico
        self.ventana = ventana          # tiempo máximo entre el tirón y el frenazo
        self.refractario = refractario
        self.gravedad = _Gravedad(g_nominal=g_nominal, tau=0.3)
        self.pico = None                # (t, dirección unitaria) del último pico
        self.hasta = 0.0

    def muestra(self, t, acel, omega=None):
        """True en el instante en que se reconoce un agitado."""
        g = self.gravedad.actualizar(t, acel, omega)
        if g is None:
            return False
        mano = [a - b for a, b in zip(acel, g)]
        fuerza = _norma(mano)
        if fuerza < self.umbral_g * self.gravedad.escala or t < self.hasta:
            return False
        direccion = [x / fuerza for x in mano]
        if self.pico and t - self.pico[0] <= self.ventana:
            opuesto = sum(a * b for a, b in zip(direccion, self.pico[1])) < -0.3
            if opuesto:
                self.pico, self.hasta = None, t + self.refractario
                return True
            if t - self.pico[0] < 0.05:
                return False                # sigue siendo el mismo tirón
        self.pico = (t, direccion)
        return False


class FiltroAcelWii:
    def __init__(self, zona_g=0.7, rampa_g=0.3):
        self.zona_g = zona_g            # movimiento de la mano por debajo: no se manda
        self.rampa_g = rampa_g          # transición suave hasta pasar entero
        self.gravedad = _Gravedad(tau=0.5, congelar_g=zona_g)

    def filtra(self, t, acel, omega=None):
        """Acelerómetro (cuentas) que verá el juego."""
        g = self.gravedad.actualizar(t, acel, omega)
        if g is None:
            return list(acel)
        mano = [a - b for a, b in zip(acel, g)]
        fuerza = _norma(mano) / self.gravedad.escala
        peso = min(1.0, max(0.0, (fuerza - self.zona_g) / self.rampa_g))
        return [b + m * peso for b, m in zip(g, mano)]
