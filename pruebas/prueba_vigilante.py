"""Partidas largas simuladas con perturbaciones realistas, para comprobar que el
verificador de signos NO invierte nada por error y SÍ detecta un eje al revés.

    python3 pruebas/prueba_vigilante.py
"""

import math
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from wiipad.autosigno import AutoSigno, Vigilante  # noqa: E402

G = 104.0
CUENTAS_POR_MS2 = G / 9.80665
fallos = 0


def ok(cond, texto):
    global fallos
    print(("  ✔ " if cond else "  ✘ ") + texto)
    fallos += not cond


def cruz(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def partida(signos, minutos, semilla, decisor, reposos=True, temblor=False, inclinacion=0.0):
    """Juego simulado: apuntar (giros pequeños y lentos), recolocarse, sacudidas
    del giro de Mario. El mando gira alrededor de la muñeca/codo (a 0,3 m), así que
    el acelerómetro mide también la aceleración lineal de la mano."""
    rnd = random.Random(semilla)
    a = [0.0, G * math.sin(inclinacion), G * math.cos(inclinacion)]   # apuntando algo hacia arriba
    w = [0.0, 0.0, 0.0]
    brazo = [0.0, -0.3, 0.0]                  # del pivote al mando, en ejes del mando (m)
    dt = 0.01
    eventos = []
    objetivo = [0.0, 0.0, 0.0]
    correccion = [1, 1, 1]                    # lo que el decisor ha ido invirtiendo
    ejes = ("pitch", "roll", "yaw")
    for k in range(int(minutos * 60 / dt)):
        t = k * dt
        # cada 3 minutos: 1 minuto jugando y 2 en reposo (pausa, mando en la mesa)
        quieto = reposos and (t % 180) >= 60
        if quieto:
            objetivo = [0.0, 0.0, 0.0]
        elif rnd.random() < 0.02:             # nuevo objetivo de puntería (rad/s)
            objetivo = [rnd.gauss(0, 0.6), rnd.gauss(0, 0.25), rnd.gauss(0, 0.8)]
        w_ant = w
        w = [x + 0.15 * (o - x) for x, o in zip(w, objetivo)]
        if not quieto and temblor:
            # correcciones rápidas de puntería (2–4 Hz), sobre todo de cabeceo y giro
            w = [w[0] + 0.5 * math.sin(2 * math.pi * 3.1 * t) + 0.3 * math.sin(2 * math.pi * 2.2 * t + 1),
                 w[1],
                 w[2] + 0.4 * math.sin(2 * math.pi * 2.7 * t + 2)]
        sacudida = not quieto and rnd.random() < 0.003   # giro de Mario: medio segundo agitando
        if sacudida:
            sac_hasta = t + 0.5
        agitando = t < locals().get("sac_hasta", -1)
        alfa = [(x - y) / dt for x, y in zip(w, w_ant)]
        a = [x + c * dt for x, c in zip(a, cruz(a, w))]
        n = math.sqrt(sum(x * x for x in a)); a = [x * G / n for x in a]
        # aceleración lineal de la mano: α × r + ω × (ω × r), en cuentas
        lineal = [x + y for x, y in zip(cruz(alfa, brazo), cruz(w, cruz(w, brazo)))]
        medido = [x + l * CUENTAS_POR_MS2 + rnd.gauss(0, 1.5) for x, l in zip(a, lineal)]
        if agitando:
            medido = [x + rnd.uniform(-250, 250) for x in medido]
        acel = [round(x) for x in medido]
        ruido = [rnd.gauss(0, 0.0017), rnd.gauss(0, 0.009), rnd.gauss(0, 0.0017)]   # alabeo ya filtrado
        if agitando:
            ruido = [rnd.gauss(0, 3) for _ in range(3)]
        if quieto:
            # en la mesa: ruido real del Motion Plus (alabeo con saltos, sin filtrar)
            ruido = [rnd.gauss(0, 0.0017), rnd.gauss(0, 0.03), rnd.gauss(0, 0.0017)]
        gyro = [c * s * x + r for c, s, x, r in zip(correccion, signos, w, ruido)]
        for ev in decisor(t, acel, gyro):
            eventos.append((round(t), *ev))
            if ev[0] == "invertir":
                correccion[ejes.index(ev[1])] *= -1
    return eventos


def decisor_antiguo():
    """La lógica de antes: datos acumulados, decide si se repite cada 3 s."""
    est = AutoSigno(g=G)
    estado = {"t": 0.0, "previa": None}

    def f(t, acel, gyro):
        est.muestra(t, acel, gyro)
        if t - estado["t"] < 3:
            return []
        estado["t"] = t
        d = est.decision()
        if d != estado["previa"]:
            estado["previa"] = d
            return []
        inv = [("invertir", e) for e, s in d.items() if s < 0]
        if inv:
            est.reiniciar(); estado["previa"] = None
        return inv
    return f


def decisor_nuevo(confirmados=()):
    v = Vigilante(g=G, confirmados=confirmados, corregir=True)
    return v.muestra


print("[partidas de 15 minutos (1 jugando, 2 en reposo…) con los signos BIEN: no debe invertir nada]")
for semilla in (1, 2, 3):
    viejo = [e for e in partida((1, 1, 1), 15, semilla, decisor_antiguo()) if e[1] == "invertir"]
    nuevo = [e for e in partida((1, 1, 1), 15, semilla, decisor_nuevo()) if e[1] == "invertir"]
    ok(not nuevo, f"semilla {semilla}: inversiones erróneas — antes {len(viejo)} {viejo[:3]}, ahora {len(nuevo)}")

print("\n[con el cabeceo AL REVÉS: debe corregirlo en ~1 minuto de juego]")
ev = partida((-1, 1, 1), 3, 4, decisor_nuevo(), reposos=False)
inv = [e for e in ev if e[1] == "invertir"]
ok(inv and inv[0][2] == "pitch" and inv[0][0] <= 90 and len(inv) == 1,
   f"invierte solo el cabeceo, a los {inv[0][0] if inv else '—'} s ({inv})")

print("\n[ejes ya confirmados en partidas anteriores: aún más difícil cambiarlos]")
ev = partida((1, 1, 1), 15, 5, decisor_nuevo(confirmados=("pitch", "roll", "yaw")))
ok(not [e for e in ev if e[1] == "invertir"], "15 minutos sin ninguna inversión")

print("\nTODO BIEN" if not fallos else f"\n{fallos} FALLOS")
sys.exit(1 if fallos else 0)
