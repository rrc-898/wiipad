"""Comprueba, mientras se juega, que los signos del giroscopio cuadran con el
acelerómetro, y dice cuál hay que invertir.

La gravedad medida por el mando (vector a, en su propio sistema de ejes) gira
cuando gira el mando. Con el convenio que usa Dolphin (verificado con su código:
un giro positivo en X hace crecer a·y), la relación es

    da/dt = a × ω

así que cada eje del giroscopio aporta un término conocido:

    pitch (X):  a × (ωx, 0, 0) = (0,       az·ωx,  −ay·ωx)
    roll  (Y):  a × (0, ωy, 0) = (−az·ωy,  0,       ax·ωy)
    yaw   (Z):  a × (0, 0, ωz) = (ay·ωz,  −ax·ωz,   0)

Se ajusta por mínimos cuadrados da/dt ≈ s_x·T_x + s_y·T_y + s_z·T_z con
muchas muestras: cada s debería salir ≈ +1. Si sale claramente negativo, ese
eje va al revés. El giro horizontal (yaw) solo se puede ver cuando el mando está
inclinado (con el mando plano no cambia la gravedad), así que solo se decide si
ha habido bastante giro de ese tipo.

Las muestras con aceleraciones bruscas (sacudidas, |a| lejos de 1 g) se descartan:
ahí el acelerómetro mide sobre todo el movimiento de la mano, no la gravedad.

Y SOLO cuentan los instantes en que el mando gira de verdad (|ω| > GIRO_MINIMO):
con el mando en reposo los términos son puro ruido. Antes también contaban, y tras
unos minutos de pausa el ruido acumulado llegaba al mínimo para decidir; el
veredicto era entonces una moneda al aire (así se invirtió el cabeceo por error
en una partida real).
"""

import math

EJES = ("pitch", "roll", "yaw")
GIRO_MINIMO = math.radians(6)     # rad/s: por debajo, el mando está prácticamente quieto


class AutoSigno:
    def __init__(self, g=104.0, min_excitacion=40.0, umbral=0.5, tau=0.6):
        self.g = g
        self.min_excitacion = min_excitacion   # Σ|T|²·dt necesaria por eje
        self.umbral = umbral                   # |s| mínimo para fiarse del signo
        self.tau = tau                         # constante de tiempo del paso bajo (s)
        self.reiniciar()

    def reiniciar(self):
        self.M = [[0.0] * 3 for _ in range(3)]
        self.b = [0.0] * 3
        self.muestras = 0
        self._af = None                        # acelerómetro filtrado (2 etapas)
        self._wf = None                        # giroscopio filtrado (2 etapas)
        self._t = None
        self._previo = None                    # (t, aceleración filtrada) para la derivada
        self._sucio_hasta = -1.0

    def muestra(self, t, acel, omega):
        """acel: cuentas (x, y, z) del acelerómetro; omega: rad/s (x=pitch, y=roll,
        z=yaw) con el signo que se le está mandando a Dolphin ahora mismo.

        Se compara SOLO la parte lenta del movimiento (paso bajo de 2.º orden, τ≈0,6 s,
        igual en acelerómetro y giroscopio). La aceleración lineal de la mano (el mando
        está a ~30 cm de la muñeca o el codo) es proporcional a la aceleración angular
        del mismo giro y va en contra del término de la gravedad, con un peso r·Ω²/g
        (0,1 a 0,3 Hz; 11 a 3 Hz): las correcciones rápidas de puntería engañaban al
        ajuste. Por debajo de ~0,5 Hz domina la gravedad."""
        mag = math.sqrt(sum(v * v for v in acel))
        if not 0.4 * self.g < mag < 2.0 * self.g:
            # sacudida (giro de Mario): el filtro queda contaminado un segundo. Lo que
            # queda entre 0,4 y 2 g (manos moviéndose) ya lo quita el paso bajo.
            self._sucio_hasta = t + 1.0
        if self._t is None:
            self._af = [list(acel), list(acel)]
            self._wf = [list(omega), list(omega)]
            self._t = t
            return
        dt = t - self._t
        if dt <= 0:
            return
        self._t = t
        k = min(1.0, dt / self.tau)
        for etapa in range(2):
            fuente_a = acel if etapa == 0 else self._af[0]
            fuente_w = omega if etapa == 0 else self._wf[0]
            self._af[etapa] = [x + k * (v - x) for x, v in zip(self._af[etapa], fuente_a)]
            self._wf[etapa] = [x + k * (v - x) for x, v in zip(self._wf[etapa], fuente_w)]
        a, w = self._af[1], self._wf[1]
        if self._previo is None or t - self._previo[0] < 0.05:
            if self._previo is None:
                self._previo = (t, list(a))
            return
        t0, a0 = self._previo
        self._previo = (t, list(a))
        if t < self._sucio_hasta:
            return
        dt = t - t0
        if max(abs(x) for x in w) < GIRO_MINIMO:
            return                                          # en reposo (o solo temblor): ruido
        am = [(x + y) / 2 for x, y in zip(a, a0)]
        if not 0.85 * self.g < math.sqrt(sum(v * v for v in am)) < 1.15 * self.g:
            return
        da = [(x - y) / dt for x, y in zip(a, a0)]
        ax, ay, az = am
        wx, wy, wz = w
        T = (  # columnas: término de cada eje
            (0.0, az * wx, -ay * wx),
            (-az * wy, 0.0, ax * wy),
            (ay * wz, -ax * wz, 0.0),
        )
        for i in range(3):
            self.b[i] += sum(T[i][k] * da[k] for k in range(3)) * dt
            for j in range(3):
                self.M[i][j] += sum(T[i][k] * T[j][k] for k in range(3)) * dt
        self.muestras += 1

    def excitacion(self):
        return [self.M[i][i] for i in range(3)]

    def estimar(self):
        """Factores s por eje (≈ +1 si el signo es correcto), o None si ese eje no
        ha tenido movimiento suficiente para decidir."""
        exc = self.excitacion()
        usar = [i for i in range(3) if exc[i] >= self.min_excitacion]
        if not usar:
            return [None, None, None]
        # mínimos cuadrados solo con los ejes que tienen información
        A = [[self.M[i][j] for j in usar] for i in usar]
        y = [self.b[i] for i in usar]
        sol = _resolver(A, y)
        res = [None, None, None]
        if sol is None:
            return res
        for k, i in enumerate(usar):
            res[i] = sol[k]
        return res

    def decision(self):
        """{eje: −1} para los ejes que van claramente al revés; {eje: +1} para
        los confirmados; los dudosos no aparecen."""
        out = {}
        for i, s in enumerate(self.estimar()):
            if s is None:
                continue
            if s <= -self.umbral:
                out[EJES[i]] = -1
            elif s >= self.umbral:
                out[EJES[i]] = +1
        return out


def _resolver(A, y):
    """Eliminación gaussiana con pivoteo (sistemas de 1×1 a 3×3)."""
    n = len(A)
    m = [row[:] + [y[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        if abs(m[p][c]) < 1e-9:
            return None
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * z for x, z in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] for i in range(n)]


class Vigilante:
    """Decide con prudencia a partir de AutoSigno, en ventanas INDEPENDIENTES.

    Cada ventana dura `ventana` segundos; al acabar, los ejes con movimiento
    suficiente dan un factor s y se empieza de cero. Para invertir un eje hacen
    falta `n_invertir` ventanas seguidas con s ≤ −umbral; si ese eje ya estaba
    confirmado (en esta sesión o en una anterior), más ventanas y más claras. Las
    ventanas sin movimiento en un eje no cuentan ni a favor ni en contra.

    Antes se decidía con datos acumulados («dos veces seguidas» eran casi los
    mismos datos), y en una partida real invirtió el cabeceo por error unos minutos.
    """

    def __init__(self, g=104.0, confirmados=(), ventana=15.0, corregir=False):
        self.est = AutoSigno(g=g)
        self.ventana = ventana
        # corregir=False (lo normal): cuando la gravedad dice que un eje va al revés
        # solo se avisa («sospecha»). Los signos base ya están comprobados con un mando
        # real, y una corrección automática equivocada invertiría el puntero en mitad
        # de la partida (pasó una vez con correcciones rápidas de puntería).
        self.corregir = corregir
        self.t0 = None
        self.racha = {e: [] for e in EJES}
        self.confirmados = set(confirmados)

    def muestra(self, t, acel, omega):
        """Devuelve [("invertir" | "sospecha" | "confirmar", eje), ...] si hay novedades."""
        self.est.muestra(t, acel, omega)
        if self.t0 is None:
            self.t0 = t
        if t - self.t0 < self.ventana:
            return []
        self.t0 = t
        factores = self.est.estimar()
        self.est.reiniciar()
        eventos = []
        for eje, s in zip(EJES, factores):
            if s is None:
                continue
            r = self.racha[eje]
            r.append(s)
            del r[:-6]
            confirmado = eje in self.confirmados
            # el yaw es el eje que peor se ve (con el mando plano la gravedad no cambia
            # al girarlo): siempre pide tanto como un eje ya confirmado
            n, umbral = (4, 0.8) if confirmado or eje == "yaw" else (3, 0.6)
            if len(r) >= n and all(x <= -umbral for x in r[-n:]):
                eventos.append(("invertir" if self.corregir else "sospecha", eje))
                if not self.corregir:
                    r.clear()                       # avisar una vez por racha, no en cada ventana
            elif not confirmado and len(r) >= 2 and all(x >= 0.6 for x in r[-2:]):
                self.confirmados.add(eje)
                eventos.append(("confirmar", eje))
        if any(ev == "invertir" for ev, _ in eventos):
            # un eje mal estimado contamina a los demás (el ajuste es conjunto)
            for eje in EJES:
                self.racha[eje].clear()
            for _, eje in eventos:
                self.confirmados.discard(eje)
        return eventos
