"""Prueba de extremo a extremo con un Wiimote simulado.

    python3 pruebas/prueba_simulada.py

Arranca el servicio en otro proceso, mueve el Wiimote falso y lee el mando
virtual exactamente como lo leería un juego (evdev), comprobando cada perfil,
los combos de HOME, el Nunchuk enchufado en caliente, el puntero IR, la
vibración del juego hacia el mando y la reconexión.
"""

import glob
import os
import select
import signal
import subprocess
import sys
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from simulador import WiimoteSimulado  # noqa: E402
from wiipad import codigos as C  # noqa: E402
from wiipad.linux_input import DispositivoEntrada  # noqa: E402

fallos = 0


def ok(cond, texto):
    global fallos
    print(("  ✔ " if cond else "  ✘ ") + texto)
    if not cond:
        fallos += 1


def buscar_nodo(nombre, espera=5.0):
    fin = time.monotonic() + espera
    while time.monotonic() < fin:
        for ev in glob.glob("/sys/class/input/event*"):
            try:
                ruta = "/dev/input/" + os.path.basename(ev)
                # espera también a que udev aplique el permiso (uaccess) al nodo nuevo
                if open(f"{ev}/device/name").read().strip() == nombre and os.access(ruta, os.R_OK | os.W_OK):
                    return ruta
            except OSError:
                pass
        time.sleep(0.1)
    return None


class LectorEspejo:
    """Lee el fichero en el que el servicio, en modo prueba, vuelca el teclado/ratón."""

    def __init__(self, ruta):
        while not os.path.exists(ruta):
            time.sleep(0.05)
        self.f = open(ruta)
        self.estado = {}
        self.rel = {}
        self.historia = []               # [(código, valor)] de teclas, en orden, con SYN = None

    def bombear(self, t=0.15):
        time.sleep(t)
        for linea in self.f.readlines():
            tipo, c, v = map(int, linea.split())
            if tipo == C.EV_REL:
                self.rel[c] = self.rel.get(c, 0) + v
            elif tipo == C.EV_KEY:
                self.estado[(tipo, c)] = v
                self.historia.append((c, v))
            elif tipo == C.EV_SYN:
                self.historia.append(None)

    def pulsadas(self):
        """Teclas que se han pulsado desde la última vez (y vacía la historia)."""
        h, self.historia = self.historia, []
        return [c for x in h if x and x[1] == 1 for c in [x[0]]], h

    def tecla(self, c):
        return self.estado.get((C.EV_KEY, c), 0)

    def tomar_rel(self):
        r, self.rel = self.rel, {}
        return r


class Lector:
    """Lee un dispositivo virtual de wiipad y recuerda su último estado."""

    def __init__(self, ruta, escritura=False):
        self.d = DispositivoEntrada(ruta, escritura=escritura)
        self.estado = {}
        self.rel = {}

    def bombear(self, t=0.15):
        fin = time.monotonic() + t
        while True:
            resto = fin - time.monotonic()
            if resto <= 0:
                return
            if select.select([self.d.fd], [], [], resto)[0]:
                for tipo, c, v in self.d.leer():
                    if tipo == C.EV_REL:
                        self.rel[c] = self.rel.get(c, 0) + v
                    elif tipo in (C.EV_KEY, C.EV_ABS):
                        self.estado[(tipo, c)] = v

    def tecla(self, c):
        return self.estado.get((C.EV_KEY, c), 0)

    def eje(self, c):
        return self.estado.get((C.EV_ABS, c), 0)

    def tomar_rel(self):
        r, self.rel = self.rel, {}
        return r


# Socket y puerto DSU propios: así no hace falta parar el servicio de verdad, y un
# Dolphin que esté abierto no se conecta al servicio de pruebas.
# Y los mandos simulados con otro nombre, para que ningún servicio de verdad los coja.
AISLADO = {"WIIPAD_SOCKET": os.path.join(os.environ.get("TMPDIR", "/tmp"), f"wiipad-prueba-{os.getpid()}.sock"),
           "WIIPAD_DSU_PUERTO": "26799",
           "WIIPAD_NOMBRE_PRUEBAS": "Wiipad Prueba Remote",
           "WIIPAD_NOMBRE_SALIDAS": "WiipadPrueba",
           "WIIPAD_VENTANA_SIGNOS": "3"}             # ventanas de 3 s para no tardar minutos
os.environ.update(AISLADO)


def esperar_conectado(espera=6.0):
    """El servicio crea el mando virtual antes de poder abrir el Wiimote (udev tarda
    un poco en dar permiso a los nodos nuevos y el servicio reintenta cada segundo)."""
    from wiipad.control import Cliente
    cli, fin = Cliente(), time.monotonic() + espera
    while time.monotonic() < fin:
        r = cli.pedir("estado")
        if r and r.get("mandos") and r["mandos"][0]["conectado"] and \
                {"nucleo", "acelerometro"} <= set(r["mandos"][0]["partes"]):
            break
        time.sleep(0.1)
    cli.cerrar()
    time.sleep(0.3)


def main():
    print("Creando Wiimote simulado…")
    sim = WiimoteSimulado(1)
    sim.acelerar(0, 0, 104)   # en reposo, boca arriba: +1 g en Z
    espejo = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"wiipad-prueba-{os.getpid()}")
    env = dict(os.environ, **AISLADO, PYTHONPATH=RAIZ, XDG_CONFIG_HOME="/nonexistent",
               WIIPAD_PRUEBA_KBM=espejo, WIIPAD_SOLO_SIMULADOS="1")
    os.environ.update(AISLADO)       # los clientes de esta prueba hablan con el servicio de pruebas
    servicio = subprocess.Popen([sys.executable, "-m", "wiipad", "ejecutar",
                                 "--config", os.path.join(RAIZ, "perfiles.toml")],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        pad_ruta = buscar_nodo("WiipadPrueba 1 (mando virtual)")
        ok(pad_ruta is not None, f"mando virtual creado ({pad_ruta})")
        pad = Lector(pad_ruta, escritura=True)
        kbm = LectorEspejo(espejo + ".1")
        esperar_conectado()

        print("\n[agarre exclusivo]")
        crudo = DispositivoEntrada(sim.nucleo.nodo())
        try:
            crudo.agarrar()
            ok(False, "el nodo crudo del Wiimote está agarrado por wiipad")
        except OSError:
            ok(True, "el nodo crudo del Wiimote está agarrado por wiipad (EBUSY)")
        crudo.cerrar()
        ok(any(on for _, on in sim.vibracion), "vibra al conectarse (aviso)")

        print("\n[perfil horizontal]")
        sim.boton("2", 1); pad.bombear()
        ok(pad.tecla(C.BTN_A) == 1, "2 → A")
        sim.boton("2", 0); pad.bombear()
        ok(pad.tecla(C.BTN_A) == 0, "soltar 2 → suelta A")
        sim.boton("ARRIBA", 1); pad.bombear()
        ok(pad.eje(C.ABS_HAT0X) == -1, "cruceta ARRIBA (apunta a la izquierda en horizontal) → DPAD izquierda")
        sim.boton("ARRIBA", 0); sim.boton("DERECHA", 1); pad.bombear()
        ok(pad.eje(C.ABS_HAT0Y) == -1 and pad.eje(C.ABS_HAT0X) == 0, "cruceta DERECHA → DPAD arriba")
        sim.boton("DERECHA", 0); pad.bombear()
        sim.pulsar("HOME", 0.05)
        pad.bombear(0.03)
        guia = pad.tecla(C.BTN_MODE)
        pad.bombear(0.3)
        ok(guia == 1 and pad.tecla(C.BTN_MODE) == 0, "HOME solo → pulsación corta de Guide")

        print("\n[sin movimiento: el acelerómetro apagado si el perfil no lo usa]")
        from wiipad.control import Cliente as _C
        _c = _C()
        time.sleep(3.5)                          # que caduque la «observación» de la app
        r = _c.pedir("estado", observar=False)
        ok("acelerometro" not in r["mandos"][0]["partes"],
           f"perfil horizontal (sin gestos): el Wiimote no enciende el acelerómetro ({r['mandos'][0]['partes']})")
        _c.cerrar()

        print("\n[vibración del juego → Wiimote]")
        time.sleep(0.3)
        sim.vibracion.clear()
        id_ef = pad.d.subir_vibracion(0xC000, 0x4000)
        pad.d.escribir(C.EV_FF, id_ef, 1)
        time.sleep(0.15)
        ok(sim.vibracion and sim.vibracion[-1][1], "el juego pide vibrar → el Wiimote vibra")
        pad.d.escribir(C.EV_FF, id_ef, 0)
        time.sleep(0.15)
        ok(sim.vibracion and not sim.vibracion[-1][1], "el juego para → el Wiimote para")

        print("\n[canal de control (lo que usa la app gráfica)]")
        from wiipad.control import Cliente
        cli = Cliente()
        r = cli.pedir("estado")
        ok(r and r["ok"] and r["mandos"][0]["conectado"], "«estado» responde con el mando conectado")
        sim.boton("A", 1); time.sleep(0.1)
        r = cli.pedir("estado")
        ok("A" in r["mandos"][0]["botones"] and "B" in r["mandos"][0]["salida"]["botones"],
           "la instantánea muestra A pulsado en el Wiimote y B en el mando virtual")
        sim.boton("A", 0)
        time.sleep(1.2)
        r = cli.pedir("estado")
        ok("ir" in r["mandos"][0]["partes"], "mientras la app mira, se abre la cámara IR aunque el perfil no la use")
        p = cli.pedir("perfiles")
        ok(p and len(p["perfiles"]) == 8 and "volante_signo" in p["calibracion"], "«perfiles» devuelve perfiles y calibración")
        cli.pedir("perfil", jugador=1, indice=2)
        ok(cli.pedir("estado")["mandos"][0]["perfil_nombre"] == "nunchuk", "cambiar de perfil desde la app")
        cli.pedir("perfil", jugador=1, indice=0)
        ok(cli.pedir("orden_inventada")["ok"] is False, "una orden desconocida da error sin tumbar el servicio")
        cli.cerrar()

        print("\n[DSU: Dolphin con giroscopio]")
        from cliente_dsu import ClienteDSU
        dsu = ClienteDSU(int(AISLADO["WIIPAD_DSU_PUERTO"]))
        pts = dsu.puertos()
        ok(len(pts) == 4 and pts[0][1] == 2 and all(p[1] == 0 for p in pts[1:]),
           "lista de puertos: jugador 1 conectado, 2-4 libres")
        sim.acelerar(10, 20, 104)
        time.sleep(2.0)       # sin giroscopio que lo explique, el filtro asume la nueva inclinación en ~1 s
        d, tam = dsu.ultimo(0.6)
        ok(d is not None and tam == 100, f"llegan paquetes de datos de 100 bytes con CRC válido ({tam})")
        ok(abs(d["ax"] - 10 / 104) < 2e-4 and abs(d["ay"] + 1.0) < 2e-4 and abs(d["az"] + 20 / 104) < 2e-4,
           f"acelerómetro en g con los ejes de Dolphin ({d['ax']:.3f}, {d['ay']:.3f}, {d['az']:.3f})")
        time.sleep(1.2)
        cli2 = Cliente()
        r = cli2.pedir("estado")
        ok("motionplus" in r["mandos"][0]["partes"] and r["mandos"][0]["dsu"],
           "con Dolphin suscrito se abre el Motion Plus")
        sim.girar(0, 0, 1676)                       # pitch ≈ +10 °/s
        time.sleep(0.2)                             # el filtro del giroscopio tarda ~30 ms en asentarse
        d, _ = dsu.ultimo()
        ok(abs(d["pitch"] - 10.0) < 0.05 and abs(d["yaw"]) < 0.05 and abs(d["roll"]) < 0.05,
           f"giro: pitch +10 °/s del Motion Plus llega como {d['pitch']:+.2f} (convenio de Dolphin)")
        sim.girar(-3351, 838, 0)                    # yaw ≈ −20, roll ≈ +5
        time.sleep(0.2)
        d, _ = dsu.ultimo()
        ok(abs(d["yaw"] + 20.0) < 0.1 and abs(d["roll"] - 5.0) < 0.1,
           f"yaw y roll en su sitio ({d['yaw']:+.2f}, {d['roll']:+.2f})")
        sim.acelerar(0, 0, 104); d, _ = dsu.ultimo()
        ok(d["ax"] != 0 and d["az"] != 0,
           "con la gravedad exacta en Z no manda X ni Y a 0 exacto (evita el NaN de Dolphin)")
        sim.boton("A", 1); d, _ = dsu.ultimo()
        ok(d["cross"] == 255, "A → Cross")
        pad.bombear(0.05)
        sim.boton("2", 1); pad.bombear(0.15)
        ok(pad.tecla(C.BTN_A) == 0, "con Dolphin conectado, el mando virtual se calla (no hay doble pulsación)")
        sim.boton("2", 0); sim.boton("A", 0)
        sim.acelerar(0, 0, 104)                     # recto, para no mover el centro del volante
        time.sleep(0.1)
        dsu.suscribir()
        sim.boton("HOME", 1); sim.pulsar("1", 0.05)
        paquetes = dsu.todos(0.3)
        sim.boton("HOME", 0)
        ok(any(p["circle"] == 255 for p in paquetes) and not any(p["ps"] or p["square"] for p in paquetes),
           "HOME + 1 → recentrar el puntero (Circle), sin mandar HOME ni 1")
        time.sleep(0.4)
        sim.pulsar("HOME", 0.05); d, _ = dsu.ultimo(0.08)
        ok(d["ps"] == 1, "HOME solo → botón HOME de la Wii (PS)")
        # sesgo: el giroscopio quieto marca +2 °/s → se aprende y se resta
        for i in range(250):
            sim.girar(0, 0, 335 + (i % 2) * 10)    # ruido de ±10 cuentas (más que el fuzz del kernel)
            time.sleep(0.01)
        d, _ = dsu.ultimo()
        r = cli2.pedir("estado")
        ok(r["mandos"][0]["giro_calibrado"] and abs(d["pitch"]) < 0.1,
           f"mando quieto 1,5 s → aprende el sesgo del giroscopio y lo resta (pitch {d['pitch']:+.2f})")
        sim.girar(0, 0, 0)

        # Mover el mando con física coherente (la gravedad gira con él) pero con el
        # alabeo del sensor AL REVÉS: el servicio tiene que darse cuenta y corregirlo.
        import math, random
        K = 8192 * 9 / 440
        rnd = random.Random(5)
        a = [0.0, 0.0, 104.0]
        print("  (moviendo el mando 16 s con el alabeo invertido: no debe corregirlo solo)…")
        t0 = time.monotonic(); paso = 0
        while time.monotonic() - t0 < 16:
            t = time.monotonic() - t0
            w = [0.9 * math.sin(1.3 * t) + 0.3 * math.sin(4.1 * t + 1),   # pitch (rad/s, convenio Dolphin)
                 0.5 * math.sin(0.9 * t + 2),                             # roll
                 1.4 * math.sin(0.7 * t + 3)]                             # yaw
            dt = 0.01
            cruz = [a[1] * w[2] - a[2] * w[1], a[2] * w[0] - a[0] * w[2], a[0] * w[1] - a[1] * w[0]]
            a = [x + c * dt for x, c in zip(a, cruz)]
            n = math.sqrt(sum(x * x for x in a)); a = [x * 104 / n for x in a]
            sim.acelerar(*[round(x + rnd.gauss(0, 1.5)) for x in a])
            # bruto del kernel = BASE · ω (los tres invertidos), y el alabeo además al revés
            p_raw = -math.degrees(w[0]) * K
            r_raw = +math.degrees(w[1]) * K                               # ← error a propósito
            y_raw = -math.degrees(w[2]) * K
            sim.girar(int(y_raw), int(r_raw), int(p_raw))
            paso += 1
            if paso % 20 == 0:
                dsu.suscribir()
            time.sleep(dt)
        r = cli2.pedir("estado")
        ok(r["mandos"][0]["giro_signos"] == [1, 1, 1],
           "con un eje del giroscopio que parece al revés NO cambia los signos por su cuenta "
           f"(giro_signos = {r['mandos'][0]['giro_signos']}; solo avisa)")
        ok("giro_sospechas" in r["mandos"][0] and "giro_verificado" in r["mandos"][0],
           f"la app recibe las comprobaciones (verificados {r['mandos'][0]['giro_verificado']}, "
           f"sospechas {r['mandos'][0]['giro_sospechas']})")
        sim.girar(0, 0, 0); sim.acelerar(0, 0, 104)
        print("  (esperando a que el cliente DSU caduque…)")
        time.sleep(5.5)
        sim.boton("2", 1); pad.bombear(0.3)
        ok(pad.tecla(C.BTN_A) == 1, "al irse Dolphin, el mando virtual vuelve a funcionar")
        sim.boton("2", 0); pad.bombear()
        r = cli2.pedir("estado")
        ok("motionplus" not in r["mandos"][0]["partes"], "y se cierra el Motion Plus (ahorra pilas)")
        cli2.cerrar()

        print("\n[HOME + (+) → perfil volante]")
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)
        pad.bombear(0.3)
        ok(pad.tecla(C.BTN_MODE) == 0, "el combo no pulsa Guide")
        sim.boton("2", 1); pad.bombear()
        ok(pad.eje(C.ABS_RZ) == 255, "en volante, 2 → RT (acelerar)")
        _c = _C(); time.sleep(1.2)
        ok("acelerometro" in _c.pedir("estado", observar=False)["mandos"][0]["partes"],
           "en volante sí se enciende el acelerómetro (lo necesita para girar)")
        _c.cerrar()
        sim.boton("2", 0)
        for _ in range(15):                     # gira: la punta (izquierda) sube
            sim.acelerar(0, 60, 85); time.sleep(0.01)
        pad.bombear()
        ok(pad.eje(C.ABS_X) > 20000, f"volante girado a la derecha → stick X = {pad.eje(C.ABS_X)}")
        for _ in range(15):
            sim.acelerar(0, 0, 104); time.sleep(0.01)
        pad.bombear()
        ok(abs(pad.eje(C.ABS_X)) < 3000, f"volante recto → stick X ≈ 0 ({pad.eje(C.ABS_X)})")
        sim.acelerar(250, 0, 104); time.sleep(0.04)          # un empujón suelto: no es agitar
        sim.acelerar(0, 0, 104); pad.bombear(0.3)
        ok(pad.tecla(C.BTN_Y) == 0, "un empujón suelto (sin vuelta) no cuenta como agitar")
        time.sleep(0.5); visto = 0
        for x in (250, -250, 250, -250):                    # vaivén: agitar de verdad
            sim.acelerar(x, 0, 104); time.sleep(0.04); pad.bombear(0.01); visto |= pad.tecla(C.BTN_Y)
        sim.acelerar(0, 0, 104); pad.bombear(0.3)
        ok(visto == 1 and pad.tecla(C.BTN_Y) == 0, "agitar de verdad (vaivén) → pulsación de Y")

        print("\n[Nunchuk enchufado en caliente → perfil nunchuk_juegos automático]")
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)     # al perfil «nunchuk»
        cli3 = Cliente()
        estado = lambda: cli3.pedir("estado")["mandos"][0]
        time.sleep(0.3)
        ok(estado()["perfil_nombre"] == "nunchuk", "antes de enchufarlo: perfil «nunchuk»")
        sim.enchufar_nunchuk()
        time.sleep(2.6)                          # explora cada segundo + 1 s de confirmación
        ok(estado()["perfil_nombre"] == "nunchuk_juegos", f"al enchufar el Nunchuk cambia solo a «{estado()['perfil_nombre']}»")
        sim.stick(0, 100); pad.bombear()
        ok(pad.eje(C.ABS_Y) < -25000, f"stick del Nunchuk arriba → stick izq Y = {pad.eje(C.ABS_Y)} (arriba es negativo)")
        sim.stick(0, 0); sim.boton_nunchuk("Z", 1); pad.bombear()
        ok(pad.eje(C.ABS_Y) == 0 and pad.eje(C.ABS_RZ) == 255, "Z → RT (Celeste agarrar, Hollow Knight dash)")
        sim.boton_nunchuk("Z", 0); sim.boton("B", 1); pad.bombear()
        ok(pad.tecla(C.BTN_X) == 1, "gatillo B → X (Celeste dash, Hollow Knight atacar)")
        sim.boton("B", 0); sim.boton("ABAJO", 1); pad.bombear()
        ok(pad.eje(C.ABS_Z) == 255, "cruceta abajo → LT mantenido (superdash de Hollow Knight)")
        sim.boton("ABAJO", 0); pad.bombear()

        print("\n[perfil raton_nunchuk: ratón completo con Wiimote + Nunchuk]")
        sim.boton("HOME", 1); sim.pulsar("A"); sim.boton("HOME", 0)          # HOME + A
        time.sleep(0.3)
        ok(estado()["perfil_nombre"] == "raton_nunchuk", "HOME + A → perfil de ratón")
        kbm.bombear(0.1); kbm.tomar_rel(); kbm.pulsadas()
        sim.stick(110, 0); kbm.bombear(0.5); sim.stick(0, 0); kbm.bombear(0.1)
        normal = kbm.tomar_rel().get(C.REL_X, 0)
        sim.boton("B", 1); time.sleep(0.05)
        sim.stick(110, 0); kbm.bombear(0.5); sim.stick(0, 0); kbm.bombear(0.1)
        sim.boton("B", 0)
        lento = kbm.tomar_rel().get(C.REL_X, 0)
        ok(normal > 400 and 0.15 < lento / normal < 0.45,
           f"stick → cursor ({normal} px en 0,5 s); con B, modo precisión ({lento} px)")
        sim.boton_nunchuk("Z", 1); kbm.bombear()
        izq = kbm.tecla(C.BTN_LEFT)
        sim.boton_nunchuk("Z", 0); sim.boton_nunchuk("C", 1); kbm.bombear()
        ok(izq == 1 and kbm.tecla(C.BTN_LEFT) == 0 and kbm.tecla(C.BTN_RIGHT) == 1, "Z → clic izquierdo, C → clic derecho")
        sim.boton_nunchuk("C", 0); kbm.bombear(); kbm.tomar_rel()
        sim.pulsar("ARRIBA", 0.1); kbm.bombear(0.1)
        r = kbm.tomar_rel()
        ok(r.get(C.REL_WHEEL_HI_RES) == 120 and r.get(C.REL_WHEEL) == 1, f"toque en ↑ → una muesca de scroll ({r})")
        sim.boton("ABAJO", 1); kbm.bombear(1.2); sim.boton("ABAJO", 0); kbm.bombear(0.1)
        r = kbm.tomar_rel()
        ok(r.get(C.REL_WHEEL, 0) <= -8, f"↓ mantenido → scroll continuo y acelerando ({r.get(C.REL_WHEEL)} muescas en 1,2 s)")
        sim.pulsar("DERECHA", 0.1); kbm.bombear(0.1)
        ok(kbm.tomar_rel().get(C.REL_HWHEEL_HI_RES) == 120, "→ → scroll horizontal")
        kbm.pulsadas()
        sim.pulsar("1", 0.1); kbm.bombear(0.2)
        corto, _ = kbm.pulsadas()
        sim.boton("1", 1); kbm.bombear(0.7); sim.boton("1", 0); kbm.bombear(0.2)
        largo, _ = kbm.pulsadas()
        ok(corto == [C.KEY_ESC] and set(largo) == {C.KEY_LEFTMETA, C.KEY_Q},
           "1: toque → Escape; mantenido → SUPER+Q (cerrar ventana), sin Escape")
        sim.pulsar("2", 0.1); kbm.bombear(0.2)
        teclas, h = kbm.pulsadas()
        i_meta = h.index((C.KEY_LEFTMETA, 1)); i_tab = h.index((C.KEY_TAB, 1))
        ok(i_meta < i_tab and None in h[i_meta:i_tab],
           "SUPER+TAB: el SUPER llega antes que el TAB, en otro paquete (si no, Hyprland no ve el atajo)")
        sim.pulsar("HOME", 0.05); kbm.bombear(0.3)
        ok(set(kbm.pulsadas()[0]) == {C.KEY_LEFTMETA, C.KEY_SPACE}, "HOME → SUPER+espacio (lanzador)")
        sim.boton("HOME", 1); sim.pulsar("A"); sim.boton("HOME", 0); time.sleep(0.3)
        ok(estado()["perfil_nombre"] == "nunchuk_juegos", "HOME + A otra vez → vuelve al perfil de antes")

        # se puede elegir otro perfil a mano con el Nunchuk puesto: el del puntero IR
        cli3.pedir("perfil", jugador=1, indice=2)
        time.sleep(1.5)
        ok(estado()["perfil_nombre"] == "nunchuk", "con el Nunchuk puesto, elegir otro perfil a mano se respeta")
        sim.puntos_ir([(300, 384), (500, 384)])   # barra de sensores vista a la izquierda del centro
        pad.bombear()
        ok(pad.eje(C.ABS_RX) != 0, f"puntero IR → stick derecho X = {pad.eje(C.ABS_RX)}")
        sim.puntos_ir([]); pad.bombear()
        ok(pad.eje(C.ABS_RX) == 0, "sin puntos IR → stick derecho a 0")
        cli3.pedir("perfil", jugador=1, indice=6)                         # otra vez nunchuk_juegos
        sim.desenchufar_nunchuk()
        time.sleep(2.6)
        ok(estado()["perfil_nombre"] == "nunchuk",
           f"al quitar el Nunchuk vuelve al perfil de antes («{estado()['perfil_nombre']}»)")
        cli3.cerrar()

        print("\n[perfil raton: IR → ratón]")
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)
        time.sleep(1.2)                          # abre la cámara IR, que este perfil sí usa
        kbm.bombear(0.1); kbm.tomar_rel()
        for x in range(400, 600, 10):
            sim.puntos_ir([(x, 384), (x + 200, 384)]); time.sleep(0.01)
        kbm.bombear(0.1)
        rel = kbm.tomar_rel()
        ok(abs(rel.get(C.REL_X, 0)) > 100, f"mover el puntero → el ratón se mueve ({rel.get(C.REL_X, 0)} px en X)")
        sim.boton("A", 1); kbm.bombear()
        ok(kbm.tecla(C.BTN_LEFT) == 1, "A → clic izquierdo")
        sim.boton("A", 0); sim.boton("MAS", 1); kbm.bombear(0.05)
        r = kbm.tomar_rel().get(C.REL_WHEEL, 0)
        kbm.bombear(0.7)
        r2 = kbm.tomar_rel().get(C.REL_WHEEL, 0)
        sim.boton("MAS", 0)
        ok(r == 1 and r2 >= 2, f"(+) → rueda arriba y se repite al mantener ({r}, luego +{r2})")

        print("\n[perfil raton_aire: B + inclinación]")
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)
        for _ in range(15):
            sim.acelerar(60, 0, 85); time.sleep(0.01)
        kbm.bombear(0.3)
        quieto = kbm.tomar_rel().get(C.REL_X, 0)
        sim.boton("B", 1)
        kbm.bombear(0.4)
        movido = kbm.tomar_rel().get(C.REL_X, 0)
        sim.boton("B", 0)
        sim.acelerar(0, 0, 104)
        ok(quieto == 0 and abs(movido) > 50, f"sin B no se mueve ({quieto}); con B sí ({movido} px)")

        print("\n[perfil teclado]")
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)
        sim.boton("2", 1); kbm.bombear()
        ok(kbm.tecla(C.KEY_Z) == 1, "2 → tecla Z")
        sim.boton("2", 0); kbm.bombear()

        print("\n[HOME + 2 desactiva la vibración del juego]")
        sim.boton("HOME", 1); sim.pulsar("2"); sim.boton("HOME", 0)
        time.sleep(0.2); sim.vibracion.clear()
        pad.d.escribir(C.EV_FF, id_ef, 1); time.sleep(0.15)
        ok(not any(on for _, on in sim.vibracion), "con la vibración desactivada no vibra")
        pad.d.escribir(C.EV_FF, id_ef, 0)

        print("\n[desconexión y reconexión]")
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)  # nunchuk_juegos
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)  # raton_nunchuk
        sim.boton("HOME", 1); sim.pulsar("MAS"); sim.boton("HOME", 0)  # vuelve a horizontal
        sim.boton("2", 1); pad.bombear()
        sim.cerrar()                              # «se apaga» con 2 pulsado
        time.sleep(1.5); pad.bombear()
        ok(pad.tecla(C.BTN_A) == 0, "al desconectarse suelta todo (no se queda A pulsado)")
        sim = WiimoteSimulado(2)                  # otro mando: reutiliza el hueco del jugador 1
        sim.acelerar(0, 0, 104)
        esperar_conectado()
        sim.boton("2", 1); pad.bombear()
        ok(pad.tecla(C.BTN_A) == 1, "un Wiimote nuevo reutiliza el mando virtual del jugador 1")
        sim.boton("2", 0)
    finally:
        servicio.send_signal(signal.SIGTERM)
        try:
            salida, _ = servicio.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            servicio.kill()
            salida, _ = servicio.communicate()
        sim.cerrar()
        for f in glob.glob(espejo + ".*"):
            os.remove(f)
    print("\n--- registro del servicio ---\n" + salida)
    ok(buscar_nodo("WiipadPrueba 1 (mando virtual)", espera=0.5) is None, "al terminar se destruyen los dispositivos virtuales")
    print(f"\n{'TODO BIEN' if fallos == 0 else f'{fallos} FALLOS'}")
    return 1 if fallos else 0


if __name__ == "__main__":
    # No hace falta parar el servicio de verdad: ignora los mandos simulados, y esta
    # prueba usa su propio socket y su propio puerto DSU.
    sys.exit(main())
