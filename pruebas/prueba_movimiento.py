"""Pruebas del detector de agitar y del filtro del acelerómetro para Dolphin.

    python3 pruebas/prueba_movimiento.py

Señales sintéticas en cuentas del Wiimote (104 por g), a 100 Hz, con la gravedad
girando con el mando (da/dt = a × ω) y ruido como el del sensor real.
"""

import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wiipad.movimiento import G, G_NUNCHUK, DetectorAgitar, FiltroAcelWii  # noqa: E402

fallos = 0


def ok(cond, texto):
    global fallos
    print(("  ✔ " if cond else "  ✘ ") + texto)
    fallos += not cond


def senal(mano, segundos, rnd, omega=lambda t: (0.0, 0.0, 0.0)):
    """[(t, acel, ω)] con gravedad girando por ω y aceleración de la mano mano(t) (en g)."""
    a = [0.0, 0.0, G]
    out = []
    for k in range(int(segundos / 0.01)):
        t = k * 0.01
        w = omega(t)
        cruz = (a[1] * w[2] - a[2] * w[1], a[2] * w[0] - a[0] * w[2], a[0] * w[1] - a[1] * w[0])
        a = [x + c * 0.01 for x, c in zip(a, cruz)]
        n = math.sqrt(sum(x * x for x in a)); a = [x * G / n for x in a]
        m = mano(t)
        out.append((t, [round(x + y * G + rnd.gauss(0, 1.2)) for x, y in zip(a, m)], w, a))
    return out


def detecta(muestras, umbral=1.6):
    d = DetectorAgitar(umbral_g=umbral)
    return sum(d.muestra(t, acel, w) for t, acel, w, _ in muestras)


rnd = random.Random(1)
print("[detector de agitar]")
quieto = lambda t: (0, 0, 0)
agitado = lambda t: (2.6 * math.sin(2 * math.pi * 5 * t), 0, 0) if 1 < t < 1.5 else (0, 0, 0)
ok(detecta(senal(agitado, 3, rnd)) >= 1, "agitar de verdad (vaivén de 2,6 g a 5 Hz) → se detecta")
golpe = lambda t: (1.9, 0.4, 0) if 1 < t < 1.06 else (0, 0, 0)
ok(detecta(senal(golpe, 3, rnd)) == 0, "un empujón suelto de 1,9 g (sin vuelta) → no cuenta")
tiron = lambda t: (2.2, 0, 0) if 1 < t < 1.05 else ((-2.2, 0, 0) if 1.08 < t < 1.13 else (0, 0, 0))
ok(detecta(senal(tiron, 3, rnd)) == 1, "un tirón rápido y su frenazo (giro de Mario) → una sola vez")
# movimiento sin querer: recolocar la mano, temblor… hasta ~0,6 g sumando los tres ejes
mano = lambda t: (0.5 * math.sin(2 * math.pi * 3 * t), 0.3 * math.sin(2 * math.pi * 2 * t), 0.2 * math.sin(7 * t))
ok(detecta(senal(mano, 10, rnd)) == 0, "10 s moviendo la mano sin querer (hasta ~0,6 g) → nada")
brusco = lambda t: (1.1 * math.sin(2 * math.pi * 3 * t), 0.5 * math.sin(2 * math.pi * 2 * t), 0)
ok(detecta(senal(brusco, 10, rnd)) == 0, "10 s de movimientos bruscos sin agitar (hasta 1,2 g) → nada")
inclinar = lambda t: (math.radians(120) if t < 0.75 else 0.0, 0, 0)
ok(detecta(senal(quieto, 3, rnd, omega=inclinar)) == 0, "inclinar el mando 90° deprisa → no es agitar")
ok(detecta(senal(lambda t: (1.3 * math.sin(2 * math.pi * 4 * t), 0, 0) if 1 < t < 1.6 else (0, 0, 0), 3, rnd)) == 0,
   "vaivén flojo de 1,3 g → no llega al umbral")

# el Nunchuk: ~204 cuentas por g; con la escala del Wiimote saltaba con la mitad de fuerza
def nunchuk(muestras):
    return [(t, [round(x * G_NUNCHUK / G) for x in acel], w, a) for t, acel, w, a in muestras]
d = DetectorAgitar(g_nominal=G_NUNCHUK)
ok(sum(d.muestra(t, a, w) for t, a, w, _ in nunchuk(senal(brusco, 10, rnd))) == 0,
   "Nunchuk: movimientos bruscos sin agitar (hasta 1,2 g) → nada")
d = DetectorAgitar(g_nominal=G_NUNCHUK)
ok(sum(d.muestra(t, a, w) for t, a, w, _ in nunchuk(senal(agitado, 3, rnd))) >= 1,
   "Nunchuk: agitarlo de verdad → se detecta")
print("\n[filtro del acelerómetro para Dolphin]")


def max_desvio(muestras, filtro):
    """Máxima diferencia (en g) entre lo que ve el juego y la gravedad real."""
    m = 0.0
    for t, acel, w, grav in muestras:
        out = filtro.filtra(t, acel, w)
        if t > 0.5:
            m = max(m, math.sqrt(sum((o - g) ** 2 for o, g in zip(out, grav))) / G)
    return m


ok(max_desvio(senal(mano, 10, rnd), FiltroAcelWii()) < 0.1,
   "moverse sin querer (hasta ~0,6 g): el juego solo ve la gravedad (desvío < 0,1 g)")
d = max_desvio(senal(agitado, 3, rnd), FiltroAcelWii())
ok(d > 2.0, f"agitar de verdad pasa entero al juego (llega {d:.1f} g de los 2,6)")
d = max_desvio(senal(quieto, 3, rnd, omega=inclinar), FiltroAcelWii())
ok(d < 0.1, f"inclinar 90° deprisa: el juego ve la inclinación al momento (desvío {d:.2f} g)")
f = FiltroAcelWii()
salida = f.filtra(0.0, [0, 0, 0])
salida = [f.filtra(0.01 * k, [10, 20, 104]) for k in range(1, 40)][-1]
ok(all(abs(a - b) < 0.5 for a, b in zip(salida, [10, 20, 104])),
   f"arranca bien aunque la primera lectura sea (0, 0, 0) → {[round(x) for x in salida]}")

print("\nTODO BIEN" if not fallos else f"\n{fallos} FALLOS")
sys.exit(1 if fallos else 0)
