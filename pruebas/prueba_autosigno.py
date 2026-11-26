"""Prueba del verificador de signos del giroscopio con física sintética.

    python3 pruebas/prueba_autosigno.py

Simula un mando que apunta a la pantalla y se mueve como en una partida (giros,
inclinaciones, temblor de la mano y alguna sacudida). El acelerómetro mide la
gravedad girando con el mando, cuantizada a cuentas enteras como el del Wiimote,
más el empuje de la mano. Al giroscopio se le invierten ejes a propósito, y
el verificador tiene que descubrir cuáles.
"""

import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wiipad.autosigno import AutoSigno  # noqa: E402

G = 104.0
fallos = 0


def ok(cond, texto):
    global fallos
    print(("  ✔ " if cond else "  ✘ ") + texto)
    fallos += not cond


def partida(signos, segundos=60, semilla=1, inclinado=True):
    """Devuelve la decisión del verificador tras `segundos` de juego simulado."""
    rnd = random.Random(semilla)
    est = AutoSigno(g=G)
    a = [0.0, 0.0, G]                     # gravedad en ejes del mando (plano)
    dt = 0.01
    fases = [rnd.uniform(0, 6.28) for _ in range(6)]
    for k in range(int(segundos / dt)):
        t = k * dt
        # movimiento de juego: barrido horizontal amplio, cabeceo moderado, algo de alabeo
        w = [0.9 * math.sin(1.3 * t + fases[0]) + 0.3 * math.sin(4.1 * t + fases[1]),   # pitch rad/s
             0.5 * math.sin(0.9 * t + fases[2]),                                         # roll
             1.4 * math.sin(0.7 * t + fases[3]) + 0.4 * math.sin(3.3 * t + fases[4])]    # yaw
        if not inclinado:
            w[0] *= 0.05
            w[1] *= 0.05
        w = [x + rnd.gauss(0, 0.01) for x in w]                # temblor
        # la gravedad gira con el mando: da/dt = a × ω
        cruz = [a[1] * w[2] - a[2] * w[1], a[2] * w[0] - a[0] * w[2], a[0] * w[1] - a[1] * w[0]]
        a = [x + c * dt for x, c in zip(a, cruz)]
        n = math.sqrt(sum(x * x for x in a))
        a = [x * G / n for x in a]
        # acelerómetro: gravedad + empuje de la mano + alguna sacudida, en cuentas enteras
        mano = [rnd.gauss(0, 3) for _ in range(3)]
        if rnd.random() < 0.002:
            mano = [rnd.uniform(-300, 300) for _ in range(3)]
        acel = [round(x + m) for x, m in zip(a, mano)]
        # giroscopio: ω con los signos de prueba, ruido y un resto de sesgo
        gyro = [s * x + rnd.gauss(0, 0.0015) + 0.001 for s, x in zip(signos, w)]
        est.muestra(t, acel, gyro)
    return est.decision(), est.estimar()


print("[verificador de signos del giroscopio]")
for signos in ((1, 1, 1), (-1, 1, -1), (1, -1, 1), (-1, -1, -1)):
    esperado = {"pitch": signos[0], "roll": signos[1], "yaw": signos[2]}
    decision, s = partida(signos)
    ok(decision == esperado,
       f"signos reales {signos}: decide {decision} (factores {[round(x, 2) for x in s]})")

decision, s = partida((-1, 1, -1), segundos=60, semilla=7, inclinado=False)
ok("yaw" not in decision or decision["yaw"] == -1,
   f"mando casi plano (el yaw apenas se ve): no decide nada falso ({decision})")

print("\nTODO BIEN" if not fallos else f"\n{fallos} FALLOS")
sys.exit(1 if fallos else 0)
