"""Un Wiimote: lee sus dispositivos del kernel, guarda su estado y lo traduce
según el perfil activo a un mando virtual (con identidad de Xbox 360, que
reconocen SDL, Steam, Proton y casi cualquier juego), un teclado y un ratón."""

import collections
import math
import os
import time

from . import codigos as C
from .autosigno import EJES as EJES_GIRO, Vigilante
from .linux_input import DispositivoEntrada, DispositivoVirtual
from .movimiento import G_NUNCHUK, DetectorAgitar, FiltroAcelWii
from .perfiles import guardar_calibracion

G = 104.0  # cuentas del acelerómetro por g (≈ (0x9A - 0x80) << 2)
GIRO_K = 8192 * 9 / 440   # cuentas del Motion Plus (kernel) por °/s
# Del Motion Plus (kernel) al convenio interno de Dolphin, por eje (pitch, roll, yaw).
# La ω interna de Dolphin va AL REVÉS que los datos brutos en los tres ejes. Pasarlos
# tal cual dejaba el puntero invertido en horizontal y peleándose con el acelerómetro
# en vertical. Comprobado con el Wii Remote Plus de RRC: AutoSigno, que compara el
# giro con cómo cambia la gravedad (da/dt = a × ω, el mismo convenio que el filtro
# de Dolphin, verificado eje por eje con una réplica de su código), lo confirmó
# jugando. Si otro mando tuviera algún eje distinto, AutoSigno lo corrige solo y lo
# guarda en «giro_signos_v2».
BASE_GIRO = (-1, -1, -1)
INFINITO = float("inf")

BOTONES = {
    "nucleo": {C.KEY_LEFT: "IZQUIERDA", C.KEY_RIGHT: "DERECHA", C.KEY_UP: "ARRIBA",
               C.KEY_DOWN: "ABAJO", C.KEY_NEXT: "MAS", C.KEY_PREVIOUS: "MENOS",
               C.BTN_1: "1", C.BTN_2: "2", C.BTN_A: "A", C.BTN_B: "B", C.BTN_MODE: "HOME"},
    "nunchuk": {C.BTN_C: "C", C.BTN_Z: "Z"},
    "clasico": {C.BTN_A: "CC_A", C.BTN_B: "CC_B", C.BTN_X: "CC_X", C.BTN_Y: "CC_Y",
                C.BTN_TL: "CC_L", C.BTN_TR: "CC_R", C.BTN_TL2: "CC_ZL", C.BTN_TR2: "CC_ZR",
                C.KEY_NEXT: "CC_MAS", C.KEY_PREVIOUS: "CC_MENOS", C.BTN_MODE: "CC_HOME",
                C.KEY_LEFT: "CC_IZQUIERDA", C.KEY_RIGHT: "CC_DERECHA",
                C.KEY_UP: "CC_ARRIBA", C.KEY_DOWN: "CC_ABAJO"},
}

# El mando clásico ya es un mando: se traduce siempre igual, por posición
# (el B de Nintendo está abajo, donde el A de Xbox).
MAPA_CLASICO = {
    "CC_B": "A", "CC_A": "B", "CC_Y": "X", "CC_X": "Y", "CC_L": "LB", "CC_R": "RB",
    "CC_ZL": "LT", "CC_ZR": "RT", "CC_MAS": "START", "CC_MENOS": "BACK",
    "CC_HOME": "GUIDE", "CC_ARRIBA": "DPAD_UP", "CC_ABAJO": "DPAD_DOWN",
    "CC_IZQUIERDA": "DPAD_LEFT", "CC_DERECHA": "DPAD_RIGHT",
}

# HOME + botón = acción interna (HOME solo, al soltarlo, hace lo que diga el perfil)
COMBOS_HOME = {"MAS": "siguiente_perfil", "MENOS": "perfil_anterior",
               "1": "calibrar", "2": "vibracion", "A": "alternar_raton"}
# dirección del scroll de cada destino: (vertical, horizontal); 120 = una muesca
SCROLL = {"WHEEL_UP": (1, 0), "WHEEL_DOWN": (-1, 0), "WHEEL_LEFT": (0, -1), "WHEEL_RIGHT": (0, 1)}

PAD_COD = {"A": C.BTN_A, "B": C.BTN_B, "X": C.BTN_X, "Y": C.BTN_Y, "LB": C.BTN_TL,
           "RB": C.BTN_TR, "BACK": C.BTN_SELECT, "START": C.BTN_START,
           "GUIDE": C.BTN_MODE, "L3": C.BTN_THUMBL, "R3": C.BTN_THUMBR}
RATON_COD = {"LEFT": C.BTN_LEFT, "RIGHT": C.BTN_RIGHT, "MIDDLE": C.BTN_MIDDLE}
MODIFICADORES = {C.KEY_LEFTCTRL, C.KEY_RIGHTCTRL, C.KEY_LEFTSHIFT, C.KEY_RIGHTSHIFT,
                 C.KEY_LEFTALT, C.KEY_RIGHTALT, C.KEY_LEFTMETA, C.KEY_RIGHTMETA}
NOMBRE_PAD = {v: k for k, v in PAD_COD.items()}
NOMBRE_RATON = {v: k for k, v in RATON_COD.items()}
NOMBRE_TECLA = {}
for _n, _v in vars(C).items():
    if _n.startswith("KEY_") and isinstance(_v, int):
        NOMBRE_TECLA.setdefault(_v, _n[4:])
EJES_PAD = {C.ABS_X: (-32768, 32767, 16, 128), C.ABS_Y: (-32768, 32767, 16, 128),
            C.ABS_RX: (-32768, 32767, 16, 128), C.ABS_RY: (-32768, 32767, 16, 128),
            C.ABS_Z: (0, 255, 0, 0), C.ABS_RZ: (0, 255, 0, 0),
            C.ABS_HAT0X: (-1, 1, 0, 0), C.ABS_HAT0Y: (-1, 1, 0, 0)}


def _limitar(v, lo=-1.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def _zona_muerta(x, y, zm):
    """Zona muerta radial reescalada: fuera de ella el recorrido sigue siendo 0..1."""
    r = math.hypot(x, y)
    if r <= zm:
        return 0.0, 0.0
    k = min(1.0, (r - zm) / (1 - zm)) / r
    return x * k, y * k


class _EspejoKbm:
    """Sustituto del teclado/ratón para las pruebas (WIIPAD_PRUEBA_KBM=fichero):
    escribe los eventos en un fichero en vez de mandarlos al escritorio, para que
    una prueba no haga clics ni pulse teclas en la ventana que tengas abierta."""

    def __init__(self, ruta):
        self.f = open(ruta, "w", buffering=1)
        self.fd = -1

    def emitir(self, tipo, codigo, valor):
        self.f.write(f"{tipo} {codigo} {valor}\n")

    def sincronizar(self):
        self.emitir(C.EV_SYN, C.SYN_REPORT, 0)

    def cerrar(self):
        self.f.close()


class Salidas:
    """Los dispositivos virtuales de un jugador y el último estado enviado."""

    def __init__(self, jugador):
        # las pruebas usan otro nombre para no confundirse con los del servicio de verdad
        base = os.environ.get("WIIPAD_NOMBRE_SALIDAS") or "Wiimote"
        self.pad = DispositivoVirtual(
            f"{base} {jugador} (mando virtual)",
            teclas=list(PAD_COD.values()), ejes=EJES_PAD, ff=True,
            bus=0x03, vendor=0x045E, product=0x028E, version=0x0114,
            phys=f"wiipad/{jugador}")
        espejo = os.environ.get("WIIPAD_PRUEBA_KBM")
        self.kbm = _EspejoKbm(f"{espejo}.{jugador}") if espejo else DispositivoVirtual(
            f"{base} {jugador} (teclado y raton)",
            teclas=list(range(1, 249)) + list(RATON_COD.values()),
            rel=[C.REL_X, C.REL_Y, C.REL_WHEEL, C.REL_HWHEEL, C.REL_WHEEL_HI_RES, C.REL_HWHEEL_HI_RES],
            bus=0x03, vendor=0x1209, product=0x0898, phys=f"wiipad/{jugador}/kbm")
        self.prev_pad = {}
        self.prev_kbm = {}
        self.acum_v = self.acum_h = 0

    def aplicar(self, pad, kbm, dx=0, dy=0, rueda=0, hrueda=0):
        """pad/kbm: {(tipo, codigo): valor} con el estado completo deseado.
        rueda/hrueda: scroll vertical/horizontal en unidades de alta resolución
        (120 = una muesca). Se manda en alta resolución (scroll suave en las apps) y,
        cada 120, la muesca clásica para las que no la entienden."""
        for disp, nuevo, prev in ((self.pad, pad, self.prev_pad), (self.kbm, kbm, self.prev_kbm)):
            cambios = False
            difs = [(clave, nuevo.get(clave, 0)) for clave in set(prev) | set(nuevo)
                    if prev.get(clave, 0) != nuevo.get(clave, 0)]
            # Atajos (SUPER+TAB…): el modificador tiene que llegar ANTES que la tecla al
            # pulsar y DESPUÉS al soltar, cada grupo en su propio paquete; si van juntos
            # en orden cualquiera, Hyprland puede ver el TAB sin el SUPER.
            es_mod = lambda c: c[0] == C.EV_KEY and c[1] in MODIFICADORES
            grupos = ([d for d in difs if es_mod(d[0]) and d[1]],
                      [d for d in difs if not es_mod(d[0])],
                      [d for d in difs if es_mod(d[0]) and not d[1]])
            hay_grupos = sum(1 for g in grupos if g) > 1
            for g in grupos:
                for clave, v in g:
                    disp.emitir(clave[0], clave[1], v)
                    cambios = True
                if g and hay_grupos:
                    disp.sincronizar()
            prev.clear()
            prev.update({k: v for k, v in nuevo.items() if v})
            if disp is self.kbm:
                self.acum_v += rueda
                self.acum_h += hrueda
                muescas_v = int(self.acum_v / 120)
                muescas_h = int(self.acum_h / 120)
                self.acum_v -= muescas_v * 120
                self.acum_h -= muescas_h * 120
                for cod, v in ((C.REL_X, dx), (C.REL_Y, dy), (C.REL_WHEEL_HI_RES, rueda),
                               (C.REL_HWHEEL_HI_RES, hrueda), (C.REL_WHEEL, muescas_v),
                               (C.REL_HWHEEL, muescas_h)):
                    if v:
                        disp.emitir(C.EV_REL, cod, v)
                        cambios = True
            if cambios:
                disp.sincronizar()

    def cerrar(self):
        self.pad.cerrar()
        self.kbm.cerrar()


class Mando:
    def __init__(self, jugador, ident, config, cal, salidas=True, agarrar=True, log=print):
        self.jugador = jugador
        self.ident = ident
        self.config = config
        self.cal = cal
        self.agarrar = agarrar
        self.log = log
        self.salidas = Salidas(jugador) if salidas else None
        self.partes = {}
        self.encontrado = None
        self.conectado = False
        self.vibracion_on = config["vibracion"]
        nombres = [p["nombre"] for p in config["perfiles"]]
        self.i_perfil = nombres.index(config["perfil_inicial"]) if config["perfil_inicial"] in nombres else 0
        self._reiniciar_estado()
        self.ff_efecto = None
        self.ff_activos = {}
        self.vibrando = False
        self.led_temporal = None   # (mascara, hasta)
        self.aviso_leds = False
        self.leds_mascara = 0
        self.observado_hasta = 0.0  # la interfaz gráfica está mirando: abre también el IR
        self.dsu_hasta = 0.0        # Dolphin pide datos por DSU: abre el Motion Plus y calla el pad
        self.dsu_sucio = False
        # cero del giroscopio (pitch, roll, yaw) en °/s; se parte del último guardado
        self.sesgo = list(cal.get("giro_sesgo", [0.0, 0.0, 0.0]))
        self.sesgo_listo = False
        # comprueba con la gravedad los signos del giroscopio (ver autosigno.py); los ejes
        # ya confirmados en otras partidas cuestan más de cambiar
        self.vigilante = Vigilante(g=G, confirmados=cal.get("giro_confirmados", []),
                                   ventana=float(os.environ.get("WIIPAD_VENTANA_SIGNOS", "15")),
                                   corregir=bool(cal.get("giro_autocorregir", False)))
        self.giro_sospechas = set()
        # cambio de perfil automático al enchufar/quitar el Nunchuk (ver _auto_nunchuk)
        self.nunchuk_aplicado = None     # último estado aplicado: True/False (None = aún nada)
        self.nunchuk_desde = None        # desde cuándo el estado actual difiere del aplicado
        self.perfil_antes_nunchuk = None
        self.giro_verificado = {e: True for e in cal.get("giro_confirmados", [])}

    def _reiniciar_estado(self):
        self.botones = set()
        self.consumidos = set()
        self.combo_usado = False
        self.pulsos = {}
        self.acel = [0.0, 0.0, G]
        self.acel_bruta = (0, 0, 0)
        self.acel_nunchuk = (0, 0, 0)
        self.ir = [[1023, 1023] for _ in range(4)]
        self.ir_pos = None
        self.ir_prev = None
        self.stick_nunchuk = [0, 0]
        self.max_nunchuk = 90.0
        self.cc_izq, self.cc_der = [0, 0], [0, 0]
        self.max_cc = 26.0
        self.refractario = {}
        self.vel_raton = (0.0, 0.0)
        self.resto = [0.0, 0.0]
        self.mov = [0.0, 0.0]
        self.ruedas_prev = set()
        self.scroll_desde = {}           # destino de rueda → desde cuándo se mantiene
        self.scroll_resto = [0.0, 0.0]
        self.precision = False
        self.t_tope = None               # desde cuándo el stick está al tope (turbo)
        self.largo_pend = {}             # botón con pulsación larga → cuándo se pulsó
        self.largo_act = set()           # botones cuya pulsación larga ya se ha disparado
        self.perfil_antes_raton = None
        self.t_tick = time.monotonic()
        # agitar: un detector por aparato (cada acelerómetro tiene su escala) y el
        # filtro del acelerómetro que se le pasa a Dolphin (ver movimiento.py)
        self.detectores = {"AGITAR": DetectorAgitar(g_nominal=G),
                           "AGITAR_NUNCHUK": DetectorAgitar(g_nominal=G_NUNCHUK)}
        self.filtro_wii = FiltroAcelWii(zona_g=self.config.get("zona_movimiento_wii", 0.7))
        self.acel_wii = None
        self.giro_bruto = [0, 0, 0]      # ABS_RX/RY/RZ del Motion Plus = yaw, roll, pitch
        self.giro_suave = None           # (pitch, roll, yaw) °/s filtrado (ver _suavizar_giro)
        self.historial_alabeo = collections.deque(maxlen=5)
        self.ventana_giro = collections.deque()

    # ------------------------------------------------------------------ perfil
    @property
    def perfil(self):
        return self.config["perfiles"][self.i_perfil]

    def dsu_activo(self):
        return time.monotonic() < self.dsu_hasta

    def _usa_ir(self):
        return "ir" in self.perfil["ejes"] or time.monotonic() < self.observado_hasta

    def _usa_acelerometro(self):
        """El acelerómetro solo se enciende si algo lo necesita. Con él encendido el
        Wiimote manda un informe ~100 veces por segundo sin parar; apagado, solo
        cuando cambia un botón o el stick: menos tráfico Bluetooth, menos pila y
        ningún «agitar» fantasma en juegos que no usan el movimiento."""
        p = self.perfil
        return (self.salidas is None                                   # monitor / calibrar
                or self.dsu_activo()                                   # Dolphin
                or time.monotonic() < self.observado_hasta             # la app está mirando
                or bool({"volante", "inclinacion"} & set(p["ejes"]))
                or "AGITAR" in p["botones"])

    def cambiar_perfil(self, paso, absoluto=None):
        n = len(self.config["perfiles"])
        self.i_perfil = (self.i_perfil + paso) % n if absoluto is None else absoluto % n
        p = self.perfil
        self.log(f"Jugador {self.jugador}: perfil «{p['nombre']}» — {p['descripcion']}")
        self.mostrar_leds(min(self.i_perfil + 1, 15), 1.5, contar=True)
        self.largo_pend.clear()
        self.largo_act.clear()
        self.vibrar_aviso(0.12)
        if self.encontrado:
            self.sincronizar_partes(self.encontrado)
        self.ir_prev = None

    def accion(self, nombre):
        if nombre == "siguiente_perfil":
            self.cambiar_perfil(+1)
        elif nombre == "perfil_anterior":
            self.cambiar_perfil(-1)
        elif nombre == "calibrar":
            self.calibrar_reposo()
        elif nombre == "alternar_raton":
            self._alternar_raton()
        elif nombre == "vibracion":
            self.vibracion_on = not self.vibracion_on
            if self.vibracion_on:
                self.vibrar_aviso(0.25)
            self.log(f"Jugador {self.jugador}: vibración {'activada' if self.vibracion_on else 'desactivada'}")

    def _alternar_raton(self):
        """HOME + A: del perfil actual al de ratón («perfil_raton» en [general]) y vuelta."""
        nombres = [p["nombre"] for p in self.config["perfiles"]]
        raton = self.config.get("perfil_raton")
        if not raton or raton not in nombres:
            return
        if self.perfil["nombre"] == raton:
            destino = self.perfil_antes_raton or self.config.get("perfil_con_nunchuk") \
                or self.config["perfil_inicial"]
            self.perfil_antes_raton = None
        else:
            self.perfil_antes_raton, destino = self.perfil["nombre"], raton
        if destino in nombres:
            self.cambiar_perfil(0, absoluto=nombres.index(destino))

    def angulos(self):
        """(cabeceo, alabeo) en grados: punta arriba/abajo y giro de muñeca."""
        ax, ay, az = self.acel
        n = math.sqrt(ax * ax + ay * ay + az * az) or 1.0
        return math.degrees(math.asin(_limitar(ay / n))), math.degrees(math.atan2(ax, az))

    def ir_crudo(self):
        """Punto medio de los LEDs vistos por la cámara (sin calibrar) o None."""
        vistos = [(x, y) for x, y in self.ir if x < 1023 and y < 1023]
        if not vistos:
            return None
        return (sum(p[0] for p in vistos) / len(vistos), sum(p[1] for p in vistos) / len(vistos))

    def calibrar_reposo(self):
        """HOME+1: la postura actual pasa a ser el centro del volante y de la inclinación."""
        cabeceo, alabeo = self.angulos()
        self.cal["volante_cero"] = cabeceo
        self.cal["cabeceo_cero"] = cabeceo
        self.cal["alabeo_cero"] = alabeo
        self.pulsos["RECENTRAR"] = time.monotonic() + 0.15   # en Dolphin: recentra el puntero
        self.log(f"Jugador {self.jugador}: centro recalibrado")
        self.vibrar_aviso(0.08)

    # ---------------------------------------------------------- dispositivos
    def sincronizar_partes(self, encontrado):
        """Abre las partes nuevas (p. ej. al enchufar el Nunchuk) y cierra las que ya no están."""
        self.encontrado = encontrado
        quiero = {"nucleo", "nunchuk", "clasico"}
        if self._usa_acelerometro():
            quiero.add("acelerometro")
        if self._usa_ir() or self.salidas is None:
            quiero.add("ir")
        if self.dsu_activo():
            quiero.add("motionplus")
        for parte in list(self.partes):
            if parte not in quiero or encontrado.partes.get(parte) != self.partes[parte].ruta:
                self._cerrar_parte(parte)
        for parte, ruta in encontrado.partes.items():
            if parte in quiero and parte not in self.partes:
                try:
                    d = DispositivoEntrada(ruta, escritura=(parte == "nucleo"))
                    if self.agarrar:
                        d.agarrar()
                except OSError as e:
                    self.log(f"Jugador {self.jugador}: no puedo abrir {ruta} ({parte}): {e.strerror}")
                    continue
                self.partes[parte] = d
                self._leer_estado_inicial(parte, d)
                if parte == "nucleo":
                    self._preparar_vibracion(d)
                if parte in ("nunchuk", "clasico"):
                    self.log(f"Jugador {self.jugador}: {parte} conectado")
        if "nucleo" in self.partes and not self.conectado:
            self.conectado = True
            self.log(f"Jugador {self.jugador}: Wiimote {self.ident} conectado "
                     f"({encontrado.modelo()}, batería {encontrado.bateria() or '?'} %)")
            self.mostrar_leds(1 << (self.jugador - 1) if self.jugador <= 4 else 0b1111)
            self.vibrar_aviso(0.2)

    def _leer_estado_inicial(self, parte, d):
        """El kernel solo avisa de los CAMBIOS: lo que ya valía antes de abrir el
        dispositivo (un stick quieto, el acelerómetro en reposo…) hay que pedirlo."""
        try:
            ejes = d.capacidades(C.EV_ABS)
        except OSError:
            return
        for codigo in ejes:
            try:
                self._eje(parte, codigo, d.absinfo(codigo)[0])
            except OSError:
                pass
        if ejes:
            self._fin_informe(parte)

    def _preparar_vibracion(self, nucleo):
        try:
            self.ff_efecto = nucleo.subir_vibracion()
        except OSError:
            self.ff_efecto = None
        self.vibrando = False

    def _cerrar_parte(self, parte):
        d = self.partes.pop(parte, None)
        if d:
            d.cerrar()
        if parte == "nunchuk":
            self.stick_nunchuk = [0, 0]
            self.botones -= {"C", "Z"}
        elif parte == "clasico":
            self.botones = {b for b in self.botones if not b.startswith("CC_")}
            self.cc_izq, self.cc_der = [0, 0], [0, 0]
        elif parte == "ir":
            self.ir_pos = self.ir_prev = None
        elif parte == "motionplus":
            self.giro_bruto = [0, 0, 0]
            self.giro_suave = None
            self.historial_alabeo.clear()
            self.ventana_giro.clear()

    def desconectar(self):
        for parte in list(self.partes):
            self._cerrar_parte(parte)
        if self.conectado:
            self.log(f"Jugador {self.jugador}: Wiimote desconectado")
        self.conectado = False
        self.ff_activos.clear()
        self._reiniciar_estado()
        self.actualizar()

    def cerrar(self):
        self.desconectar()
        if self.salidas:
            self.salidas.cerrar()

    def descriptores(self):
        fds = [(d.fd, ("parte", p)) for p, d in self.partes.items()]
        if self.salidas:
            fds.append((self.salidas.pad.fd, ("ff", None)))
        return fds

    # ---------------------------------------------------------------- lectura
    def leer(self, parte):
        try:
            eventos = self.partes[parte].leer()
        except OSError:
            if parte == "nucleo":
                self.desconectar()
            else:
                self._cerrar_parte(parte)
                self.actualizar()
            return
        cambio = False
        for t, c, v in eventos:
            if t == C.EV_KEY and c in BOTONES.get(parte, {}):
                self._boton(BOTONES[parte][c], v != 0)
                cambio = True
            elif t == C.EV_ABS:
                self._eje(parte, c, v)
                cambio = True
            elif t == C.EV_SYN and cambio:
                self._fin_informe(parte)
                self.actualizar()
                self.dsu_sucio = True
                cambio = False

    def _boton(self, nombre, pulsado):
        if pulsado:
            if nombre in self.botones:
                return
            self.botones.add(nombre)
            if nombre == "HOME":
                self.combo_usado = False
            elif "HOME" in self.botones and nombre in COMBOS_HOME:
                self.combo_usado = True
                self.consumidos.add(nombre)
                self.accion(COMBOS_HOME[nombre])
                return
            if nombre in self.perfil["largo"]:
                # con pulsación larga: no se sabe cuál es hasta soltar o pasar el tiempo
                self.largo_pend[nombre] = time.monotonic()
                return
            self._acciones(self.perfil["botones"].get(nombre, []))
        else:
            self.botones.discard(nombre)
            self.consumidos.discard(nombre)
            if nombre == "HOME" and not self.combo_usado:
                self.pulsos["HOME"] = time.monotonic() + 0.12
            if self.largo_pend.pop(nombre, None) is not None:
                # soltado antes de tiempo: pulsación corta (un toque de lo normal)
                self.pulsos[nombre] = time.monotonic() + 0.08
                self._acciones(self.perfil["botones"].get(nombre, []))
            self.largo_act.discard(nombre)

    def _acciones(self, destinos):
        for destino in destinos:
            if destino.startswith("accion:"):
                self.accion(destino[7:])

    def _eje(self, parte, c, v):
        if parte == "acelerometro":
            if c in (C.ABS_RX, C.ABS_RY, C.ABS_RZ):
                i = c - C.ABS_RX
                b = list(self.acel_bruta)
                b[i] = v
                self.acel_bruta = tuple(b)
        elif parte == "ir" and C.ABS_HAT0X <= c <= C.ABS_HAT3Y:
            i = c - C.ABS_HAT0X
            self.ir[i // 2][i % 2] = v
        elif parte == "nunchuk":
            if c == C.ABS_HAT0X:
                self.stick_nunchuk[0] = v
            elif c == C.ABS_HAT0Y:
                self.stick_nunchuk[1] = v
            elif c in (C.ABS_RX, C.ABS_RY, C.ABS_RZ):
                b = list(self.acel_nunchuk)
                b[c - C.ABS_RX] = v
                self.acel_nunchuk = tuple(b)
        elif parte == "motionplus":
            if c in (C.ABS_RX, C.ABS_RY, C.ABS_RZ):
                self.giro_bruto[c - C.ABS_RX] = v
        elif parte == "clasico":
            if c == C.ABS_HAT1X:
                self.cc_izq[0] = v
            elif c == C.ABS_HAT1Y:
                self.cc_izq[1] = v
            elif c == C.ABS_HAT2X:
                self.cc_der[0] = v
            elif c == C.ABS_HAT2Y:
                self.cc_der[1] = v

    def _fin_informe(self, parte):
        ahora = time.monotonic()
        if parte == "acelerometro":
            # Sin filtro propio: el kernel ya quita el temblor (fuzz=2) y además no
            # reenvía valores repetidos, así que un filtro por evento se quedaría a
            # medio camino al dejar el mando quieto.
            self.acel = list(self.acel_bruta)
            self._agitar("AGITAR", self.acel_bruta, ahora)
        elif parte == "nunchuk":
            self._agitar("AGITAR_NUNCHUK", self.acel_nunchuk, ahora)
        elif parte == "ir":
            self._procesar_ir()

    # ------------------------------------------------------- giroscopio (M+)
    def _giro_sin_corregir(self):
        """(pitch, roll, yaw) en °/s tal cual: el kernel da RX = yaw, RY = roll, RZ = pitch."""
        y, r, p = self.giro_bruto
        return p / GIRO_K, r / GIRO_K, y / GIRO_K

    def giro_dps(self):
        """(pitch, roll, yaw) en °/s del sensor, suavizado y sin el sesgo."""
        g = self.giro_suave or self._giro_sin_corregir()
        return tuple(v - b for v, b in zip(g, self.sesgo))

    def giro_dolphin(self):
        """Velocidad angular (pitch, roll, yaw) en °/s con el convenio interno de
        Dolphin: la que tiene que reconstruir a partir del paquete DSU."""
        signos = self.cal.get("giro_signos_v2", [1, 1, 1])
        return tuple(v * b * k for v, b, k in zip(self.giro_dps(), BASE_GIRO, signos))

    def _verificar_signos(self, ahora):
        """Pasa los datos al Vigilante y aplica lo que decida: invertir un eje que va
        al revés (y guardarlo) o darlo por confirmado."""
        w = [math.radians(v) for v in self.giro_dolphin()]
        for evento, eje in self.vigilante.muestra(ahora, self.acel_bruta, w):
            if evento == "confirmar":
                self.giro_verificado[eje] = True
                self.giro_sospechas.discard(eje)
                self.log(f"Jugador {self.jugador}: giroscopio ({eje}) comprobado con la gravedad: correcto")
            elif evento == "sospecha":
                if eje not in self.giro_sospechas:
                    self.giro_sospechas.add(eje)
                    self.log(f"Jugador {self.jugador}: el giroscopio ({eje}) parece ir al revés según la "
                             f"gravedad. No se cambia solo: si el puntero va mal en ese eje, pon -1 en su "
                             f"posición de «giro_signos_v2» (calibracion.json)")
                continue
            else:
                signos = list(self.cal.get("giro_signos_v2", [1, 1, 1]))
                signos[EJES_GIRO.index(eje)] *= -1
                self.cal["giro_signos_v2"] = signos
                self.giro_verificado.pop(eje, None)
                self.log(f"Jugador {self.jugador}: el giroscopio iba al revés en {eje}; "
                         f"corregido (giro_signos_v2 = {signos})")
                self.vibrar_aviso(0.15)
            self.cal["giro_confirmados"] = sorted(self.giro_verificado)
            try:
                guardar_calibracion(self.cal)
            except OSError:
                pass

    def _suavizar_giro(self):
        """Filtro aplicado POR TIEMPO (cada ~10 ms en tick), así no se queda a medias
        si el kernel deja de mandar eventos porque el valor no cambia.

        - cabeceo y giro: paso bajo de ~10 ms (su ruido es pequeño, σ ≈ 0,1 °/s);
        - alabeo: en el Motion Plus de RRC tiene saltos sueltos de hasta ±10 °/s con
          el mando quieto. Se quitan con una mediana de 5 muestras (~50 ms) y un paso
          bajo algo mayor. El alabeo apenas mueve el puntero, así que el retraso no
          se nota; sin filtrar, hacía creer a Dolphin que el mando estaba girado sobre
          su eje y el movimiento horizontal se colaba en el vertical."""
        p, r, y = self._giro_sin_corregir()
        self.historial_alabeo.append(r)
        r = sorted(self.historial_alabeo)[len(self.historial_alabeo) // 2]
        if self.giro_suave is None:
            self.giro_suave = [p, r, y]
        else:
            sp, sr, sy = self.giro_suave
            self.giro_suave = [sp + 0.5 * (p - sp), sr + 0.35 * (r - sr), sy + 0.5 * (y - sy)]

    def _actualizar_sesgo(self, ahora):
        """El cero del giroscopio varía de un mando a otro y con la temperatura (el
        kernel resta el nominal, 8192). Cuando el mando lleva 1,5 s en reposo, la
        media de ese rato es el sesgo.

        «En reposo» exige las dos cosas:
        - acelerómetro: dejado en la mesa varía como mucho una o dos cuentas por
          eje; en la mano tiembla bastante más;
        - giroscopio (ya filtrado, ruido real ≈ 0,05–0,08 °/s): NINGUNA muestra a
          más de 1 °/s de la media. Con la desviación típica no basta: al empezar
          a girar, 2 o 3 muestras entre 150 apenas la mueven y se colaría parte
          del giro en el sesgo."""
        g = self.giro_suave or self._giro_sin_corregir()
        ventana = self.ventana_giro
        ventana.append((ahora, *g, *self.acel_bruta))
        while ventana and ahora - ventana[0][0] > 1.5:
            ventana.popleft()
        if len(ventana) < 50 or ahora - ventana[0][0] < 1.4:
            return
        n = len(ventana)
        medias = [sum(m[i] for m in ventana) / n for i in (1, 2, 3)]
        alejadas = max(abs(m[i] - medias[i - 1]) for m in ventana for i in (1, 2, 3))
        rangos_acel = [max(m[i] for m in ventana) - min(m[i] for m in ventana) for i in (4, 5, 6)]
        if alejadas < 1.0 and max(rangos_acel) <= 3:
            # Primera vez: la media entera. Después, un 30 % (por si era la mano muy
            # quieta y no reposo de verdad)… salvo que siga quieto sin interrupción
            # (dejado en la mesa): entonces es reposo seguro y vale la media entera.
            seguido = ahora - getattr(self, "t_quieto", 0) < 0.1
            k = 1.0 if not self.sesgo_listo or seguido else 0.3
            self.t_quieto = ahora
            self.sesgo = [b + k * (m - b) for b, m in zip(self.sesgo, medias)]
            if not self.sesgo_listo:
                self.sesgo_listo = True
                self.log(f"Jugador {self.jugador}: giroscopio calibrado (sesgo "
                         f"{self.sesgo[0]:+.1f} {self.sesgo[1]:+.1f} {self.sesgo[2]:+.1f} °/s)")
                self.vibrar_aviso(0.1)
                # se guarda para empezar con él la próxima vez (cambia poco)
                self.cal["giro_sesgo"] = [round(b, 3) for b in self.sesgo]
                try:
                    guardar_calibracion(self.cal)
                except OSError:
                    pass

    def acel_para_wii(self):
        """Acelerómetro (cuentas) que verá el juego de Wii: los movimientos pequeños
        de la mano no llegan, la gravedad y los agitados de verdad sí."""
        return self.acel_wii or list(self.acel_bruta)

    def activos_dsu(self):
        """Botones y gestos que se mandan por DSU (HOME solo, combos fuera)."""
        ahora = time.monotonic()
        pulsos = {k for k, t in self.pulsos.items() if t > ahora}
        return (self.botones - {"HOME"} - self.consumidos) | pulsos

    def _agitar(self, nombre, v, ahora):
        """Agitar = un vaivén fuerte (tirón y frenazo en sentido contrario), medido
        sobre la aceleración de la mano sin la gravedad: un movimiento sin querer o
        inclinar el mando no cuentan (ver movimiento.DetectorAgitar)."""
        det = self.detectores[nombre]
        det.umbral_g = self.perfil["opciones"]["umbral_agitar"]
        omega = None
        if nombre == "AGITAR" and "motionplus" in self.partes:
            omega = [math.radians(x) for x in self.giro_dolphin()]
        if det.muestra(ahora, v, omega):
            self.pulsos[nombre] = ahora + 0.15

    def _procesar_ir(self):
        crudo = self.ir_crudo()
        if not crudo:
            self.ir_pos = self.ir_prev = None
            return
        mx, my = crudo
        cal = self.cal
        nx = (mx - cal["ir_x1"]) / ((cal["ir_x2"] - cal["ir_x1"]) or 1)
        ny = (my - cal["ir_y1"]) / ((cal["ir_y2"] - cal["ir_y1"]) or 1)
        if self.ir_pos:  # suavizado ligero contra el temblor de la mano
            nx = self.ir_pos[0] + 0.6 * (nx - self.ir_pos[0])
            ny = self.ir_pos[1] + 0.6 * (ny - self.ir_pos[1])
        self.ir_prev, self.ir_pos = self.ir_pos, (nx, ny)
        if self.perfil["ejes"].get("ir") == "raton" and self.ir_prev:
            s = self.perfil["opciones"]["sensibilidad_ir"]
            self.mov[0] += (nx - self.ir_prev[0]) * s
            self.mov[1] += (ny - self.ir_prev[1]) * s

    # ------------------------------------------------------------- traducción
    def valor_eje(self, fuente):
        """(x, y) en -1..1 con y positivo hacia arriba, o None si no hay dato."""
        opc, cal = self.perfil["opciones"], self.cal
        zm = opc["zona_muerta"]
        if fuente == "stick_nunchuk":
            if "nunchuk" not in self.partes:
                return None
            x, y = self.stick_nunchuk
            self.max_nunchuk = max(self.max_nunchuk, abs(x), abs(y))
            return _zona_muerta(x / self.max_nunchuk, y / self.max_nunchuk, zm)
        if fuente in ("volante", "inclinacion"):
            if "acelerometro" not in self.partes:
                return None
            cabeceo, alabeo = self.angulos()
            amax = opc["angulo_max"]
            if fuente == "volante":
                x = _limitar((cabeceo - cal["volante_cero"]) * cal["volante_signo"] / amax)
                return _zona_muerta(x, 0.0, zm * 0.5)
            x = _limitar((alabeo - cal["alabeo_cero"]) * cal["alabeo_signo"] / amax)
            y = _limitar((cabeceo - cal["cabeceo_cero"]) * cal["cabeceo_signo"] / amax)
            return _zona_muerta(x, y, zm)
        if fuente == "ir":
            if not self.ir_pos:
                return None
            g = opc["ganancia_ir_stick"]
            return (_limitar((self.ir_pos[0] - 0.5) * 2 * g),
                    _limitar(-(self.ir_pos[1] - 0.5) * 2 * g))
        return None

    def actualizar(self):
        if not self.salidas:
            return
        ahora = time.monotonic()
        self.pulsos = {k: t for k, t in self.pulsos.items() if t > ahora}
        if self.dsu_activo():
            # Dolphin recibe el mando por DSU: el pad y el teclado virtuales se callan
            # (si no, el juego vería cada pulsación dos veces o el ratón se movería solo)
            self.vel_raton = (0.0, 0.0)
            self.salidas.aplicar({}, {})
            return
        activos = (self.botones - {"HOME"} - self.consumidos - set(self.largo_pend)
                   - self.largo_act) | set(self.pulsos)
        pad_b, teclas, raton_b, ruedas, mods = set(), set(), set(), set(), set()
        sticks = {"STICK_IZQ": [0.0, 0.0], "STICK_DER": [0.0, 0.0]}

        def destino_boton(d):
            tipo, nombre = d.split(":", 1)
            if tipo == "pad":
                pad_b.add(nombre)
            elif tipo == "key":
                teclas.add(getattr(C, "KEY_" + nombre))
            elif tipo == "mouse":
                (ruedas if nombre.startswith("WHEEL") else raton_b).add(nombre)
            elif tipo == "mod":
                mods.add(nombre)

        for fuente in self.largo_act:                     # pulsaciones largas en curso
            for d in self.perfil["largo"].get(fuente, []):
                destino_boton(d)
        for fuente in activos:
            if fuente.startswith("CC_"):
                if fuente in MAPA_CLASICO:
                    pad_b.add(MAPA_CLASICO[fuente])
                continue
            for d in self.perfil["botones"].get(fuente, []):
                destino_boton(d)

        self.vel_raton = (0.0, 0.0)
        for fuente, destino in self.perfil["ejes"].items():
            v = self.valor_eje(fuente)
            if v is None:
                continue
            x, y = v
            if destino.startswith("pad:STICK"):
                s = sticks[destino[4:]]
                s[0] += x
                s[1] += y
            elif destino == "pad:DPAD" or destino.startswith("teclas:"):
                dirs = [y > 0.5, y < -0.5, x < -0.5, x > 0.5]   # arriba abajo izq der
                if destino == "pad:DPAD":
                    nombres = ["pad:DPAD_UP", "pad:DPAD_DOWN", "pad:DPAD_LEFT", "pad:DPAD_RIGHT"]
                else:
                    nombres = ["key:" + t.strip() for t in destino[7:].split(",")]
                for activo, d in zip(dirs, nombres):
                    if activo:
                        destino_boton(d)
            elif destino == "raton" and fuente != "ir":
                emb = self.perfil["opciones"]["embrague"]
                if not emb or emb in self.botones:
                    self.vel_raton = (x, y)

        # mando clásico: sticks fijos
        if "clasico" in self.partes:
            m = self.max_cc = max(self.max_cc, *map(abs, self.cc_izq + self.cc_der))
            zm = self.perfil["opciones"]["zona_muerta"]
            for nombre, (x, y) in (("STICK_IZQ", self.cc_izq), ("STICK_DER", self.cc_der)):
                x, y = _zona_muerta(x / m, y / m, zm)
                sticks[nombre][0] += x
                sticks[nombre][1] += y

        pad = {}
        for nombre in pad_b:
            if nombre in PAD_COD:
                pad[(C.EV_KEY, PAD_COD[nombre])] = 1
        pad[(C.EV_ABS, C.ABS_Z)] = 255 if "LT" in pad_b else 0
        pad[(C.EV_ABS, C.ABS_RZ)] = 255 if "RT" in pad_b else 0
        pad[(C.EV_ABS, C.ABS_HAT0X)] = ("DPAD_RIGHT" in pad_b) - ("DPAD_LEFT" in pad_b)
        pad[(C.EV_ABS, C.ABS_HAT0Y)] = ("DPAD_DOWN" in pad_b) - ("DPAD_UP" in pad_b)
        for nombre, (ex, ey) in (("STICK_IZQ", (C.ABS_X, C.ABS_Y)), ("STICK_DER", (C.ABS_RX, C.ABS_RY))):
            x, y = sticks[nombre]
            pad[(C.EV_ABS, ex)] = int(_limitar(x) * 32767)
            pad[(C.EV_ABS, ey)] = int(-_limitar(y) * 32767)   # evdev: arriba = negativo
        kbm = {(C.EV_KEY, k): 1 for k in teclas}
        for nombre in raton_b:
            kbm[(C.EV_KEY, RATON_COD[nombre])] = 1

        self.precision = "PRECISION" in mods
        rueda = hrueda = 0
        if ruedas - self.ruedas_prev:
            # cada pulsación nueva empieza de cero: si quedara un resto de un scroll
            # anterior (p. ej. −100), un toque no llegaría a la muesca entera
            self.salidas.acum_v = self.salidas.acum_h = 0
            self.scroll_resto = [0.0, 0.0]
        for r in ruedas - self.ruedas_prev:   # recién pulsada: una muesca ya
            v, h = SCROLL[r]
            rueda += 120 * v
            hrueda += 120 * h
            self.scroll_desde[r] = ahora
        for r in self.ruedas_prev - ruedas:
            self.scroll_desde.pop(r, None)
        self.ruedas_prev = ruedas

        dx, dy = self._tomar_movimiento()
        self.salidas.aplicar(pad, kbm, dx, dy, rueda, hrueda)

    def _tomar_movimiento(self):
        self.resto[0] += self.mov[0]
        self.resto[1] += self.mov[1]
        self.mov = [0.0, 0.0]
        dx, dy = int(self.resto[0]), int(self.resto[1])
        self.resto[0] -= dx
        self.resto[1] -= dy
        return dx, dy

    # ------------------------------------------------------------------- tick
    def necesita_tick(self):
        return bool(self.pulsos or self.ff_activos or self.scroll_desde or self.led_temporal
                    or self.largo_pend or self.vel_raton != (0.0, 0.0))

    def _auto_nunchuk(self, ahora):
        """Al enchufar el Nunchuk pasa al perfil «perfil_con_nunchuk» y al quitarlo
        vuelve al que hubiera antes. Solo si el estado dura 1 s (el kernel a veces
        recrea el dispositivo del Nunchuk, p. ej. al activar el Motion Plus), y nunca
        mientras Dolphin usa el mando por DSU."""
        objetivo = self.config.get("perfil_con_nunchuk")
        if not objetivo or not self.conectado or self.dsu_activo():
            self.nunchuk_desde = None
            return
        hay = "nunchuk" in self.partes
        if hay == self.nunchuk_aplicado:
            self.nunchuk_desde = None
            return
        if self.nunchuk_aplicado is None and not hay:
            self.nunchuk_aplicado = False    # al conectar sin Nunchuk no se toca el perfil
            return
        if self.nunchuk_desde is None:
            self.nunchuk_desde = ahora
            return
        if ahora - self.nunchuk_desde < 1.0:
            return
        self.nunchuk_aplicado, self.nunchuk_desde = hay, None
        nombres = [p["nombre"] for p in self.config["perfiles"]]
        if hay:
            self.perfil_antes_nunchuk = self.perfil["nombre"]
            destino = objetivo
        else:
            destino = self.perfil_antes_nunchuk or self.config["perfil_inicial"]
            self.perfil_antes_nunchuk = None
        if destino in nombres and destino != self.perfil["nombre"]:
            self.log(f"Jugador {self.jugador}: Nunchuk {'enchufado' if hay else 'quitado'} → perfil «{destino}»")
            self.cambiar_perfil(0, absoluto=nombres.index(destino))

    def tick(self):
        ahora = time.monotonic()
        dt = min(0.05, ahora - self.t_tick)
        self.t_tick = ahora
        self._auto_nunchuk(ahora)
        if self.dsu_activo() and "acelerometro" in self.partes:
            omega = [math.radians(x) for x in self.giro_dolphin()] if "motionplus" in self.partes else None
            self.acel_wii = self.filtro_wii.filtra(ahora, self.acel_bruta, omega)
        if "motionplus" in self.partes and ahora - getattr(self, "t_sesgo", 0) >= 0.01:
            # por tiempo y no por evento: si el giro no cambia, el kernel no manda nada
            self.t_sesgo = ahora
            self._suavizar_giro()
            self._actualizar_sesgo(ahora)
            self._verificar_signos(ahora)
        self._actualizar_vibracion(ahora)
        if self.led_temporal and ahora >= self.led_temporal[1]:
            self.led_temporal = None
            self.mostrar_leds(1 << (self.jugador - 1) if self.jugador <= 4 else 0b1111)
        if not self.salidas:
            return
        opc = self.perfil["opciones"]
        # pulsaciones largas que ya han cumplido el tiempo
        for nombre, desde in list(self.largo_pend.items()):
            if ahora - desde >= opc["largo_s"]:
                del self.largo_pend[nombre]
                self.largo_act.add(nombre)
                self.vibrar_aviso(0.04)                  # se nota que ha entrado la larga
                self._acciones(self.perfil["largo"].get(nombre, []))
                self.actualizar()
        # scroll mantenido: suave y cada vez más rápido (de 8 a 24 muescas/s)
        rueda = hrueda = 0
        for r, desde in self.scroll_desde.items():
            t = ahora - desde
            if t > 0.3:
                muescas_s = 8 + min(16.0, (t - 0.3) * 12)
                v, h = SCROLL[r]
                self.scroll_resto[0] += v * muescas_s * 120 * dt
                self.scroll_resto[1] += h * muescas_s * 120 * dt
        rueda, hrueda = int(self.scroll_resto[0]), int(self.scroll_resto[1])
        self.scroll_resto[0] -= rueda
        self.scroll_resto[1] -= hrueda
        vx, vy = self.vel_raton
        if vx or vy:
            vel = opc["velocidad_raton"]
            if self.precision:
                vel *= opc["precision"]
                self.t_tope = None
            elif max(abs(vx), abs(vy)) > 0.95:          # stick al tope: turbo progresivo
                self.t_tope = self.t_tope or ahora
                extra = min(1.0, max(0.0, (ahora - self.t_tope - 0.5) / 0.5))
                vel *= 1 + extra * (opc["turbo"] - 1)
            else:
                self.t_tope = None
            self.mov[0] += vx * abs(vx) * vel * dt     # curva cuadrática: más precisión cerca del centro
            self.mov[1] += -vy * abs(vy) * vel * dt
        else:
            self.t_tope = None
        if any(t <= ahora for t in self.pulsos.values()):
            self.actualizar()
        dx, dy = self._tomar_movimiento()
        if dx or dy or rueda or hrueda:
            self.salidas.aplicar(dict(self.salidas.prev_pad), dict(self.salidas.prev_kbm), dx, dy, rueda, hrueda)

    # -------------------------------------------------------------- vibración
    def atender_ff(self):
        """El juego ha mandado algo al mando virtual (subir efecto o reproducirlo)."""
        ahora = time.monotonic()
        for ident, veces in self.salidas.pad.atender_ff():
            ef = self.salidas.pad.efectos.get(ident)
            if veces > 0 and ef and ef.intensidad >= 0.12:
                dur = ef.duracion / 1000 if ef.duracion else INFINITO
                self.ff_activos[ident] = ahora + dur * max(1, veces)
            else:
                self.ff_activos.pop(ident, None)
        self._actualizar_vibracion(ahora)

    def vibrar_aviso(self, segundos):
        self.ff_activos["aviso"] = time.monotonic() + segundos
        self._actualizar_vibracion(time.monotonic())

    def _actualizar_vibracion(self, ahora):
        self.ff_activos = {k: t for k, t in self.ff_activos.items() if t > ahora}
        # los avisos propios (conectar, cambiar de perfil) vibran siempre; los del juego, si está activada
        quiero = "aviso" in self.ff_activos or (self.vibracion_on and bool(self.ff_activos))
        nucleo = self.partes.get("nucleo")
        if quiero != self.vibrando and nucleo and self.ff_efecto is not None:
            try:
                nucleo.escribir(C.EV_FF, self.ff_efecto, 1 if quiero else 0)
                self.vibrando = quiero
            except OSError:
                pass

    # ------------------------------------------------------------------- LEDs
    def mostrar_leds(self, valor, segundos=None, contar=False):
        if not self.config["leds"] or not self.encontrado:
            return
        mascara = (1 << min(valor, 4)) - 1 if contar else valor
        if segundos:
            self.led_temporal = (mascara, time.monotonic() + segundos)
        self.leds_mascara = mascara
        for i, ruta in enumerate(self.encontrado.rutas_leds()):
            try:
                with open(ruta, "w") as f:
                    f.write("1" if mascara >> i & 1 else "0")
            except OSError as e:
                if not self.aviso_leds:
                    self.aviso_leds = True
                    self.log(f"(no puedo encender los LEDs: {e.strerror}; instala la regla udev con instalar.sh)")
                return

    # ---------------------------------------------------------------- monitor
    def instantanea(self):
        """Estado completo en un dict serializable (para la interfaz gráfica)."""
        e = self.encontrado
        ax, ay, az = self.acel_bruta
        d = {
            "jugador": self.jugador, "ident": self.ident, "conectado": self.conectado,
            "modelo": e.modelo() if e else None, "extension": e.extension() if e else None,
            "bateria": e.bateria() if e else None,
            "perfil": self.i_perfil, "perfil_nombre": self.perfil["nombre"],
            "vibracion_on": self.vibracion_on, "vibrando": self.vibrando,
            "leds": self.leds_mascara, "partes": sorted(self.partes),
            "dsu": self.dsu_activo(), "giro": list(self.giro_dolphin()) if "motionplus" in self.partes else None,
            "giro_signos": list(self.cal.get("giro_signos_v2", [1, 1, 1])),
            "giro_verificado": sorted(self.giro_verificado),
            "giro_sospechas": sorted(self.giro_sospechas),
            "giro_calibrado": self.sesgo_listo,
            "botones": sorted(self.botones),
            "acel": [ax, ay, az], "g": math.sqrt(ax * ax + ay * ay + az * az) / G,
            "angulos": list(self.angulos()),
            "agitar": "AGITAR" in self.pulsos,
            "ejes": {f: self.valor_eje(f) for f in ("volante", "inclinacion", "stick_nunchuk", "ir")},
            "ir": [[x, y] for x, y in self.ir if x < 1023 and y < 1023] if "ir" in self.partes else None,
            "ir_crudo": self.ir_crudo() if "ir" in self.partes else None,
            "ir_pos": self.ir_pos,
            "nunchuk": {"stick": self.stick_nunchuk, "max": self.max_nunchuk,
                        "acel": list(self.acel_nunchuk)} if "nunchuk" in self.partes else None,
            "clasico": {"izq": self.cc_izq, "der": self.cc_der, "max": self.max_cc}
            if "clasico" in self.partes else None,
        }
        if self.salidas:
            pad, kbm = self.salidas.prev_pad, self.salidas.prev_kbm
            eje = lambda c: pad.get((C.EV_ABS, c), 0)
            d["salida"] = {
                "botones": sorted(NOMBRE_PAD[c] for (t, c) in pad if t == C.EV_KEY and c in NOMBRE_PAD),
                "lx": eje(C.ABS_X), "ly": eje(C.ABS_Y), "rx": eje(C.ABS_RX), "ry": eje(C.ABS_RY),
                "lt": eje(C.ABS_Z), "rt": eje(C.ABS_RZ), "hx": eje(C.ABS_HAT0X), "hy": eje(C.ABS_HAT0Y),
                "teclas": sorted(NOMBRE_TECLA.get(c, str(c)) for (t, c) in kbm
                                 if t == C.EV_KEY and c not in NOMBRE_RATON),
                "raton": sorted(NOMBRE_RATON[c] for (t, c) in kbm if t == C.EV_KEY and c in NOMBRE_RATON),
                "raton_vel": list(self.vel_raton),
            }
        return d

    def resumen(self):
        """Texto con el estado en vivo (para `wiipad monitor` y `--ver`)."""
        ax, ay, az = self.acel_bruta
        g = math.sqrt(ax * ax + ay * ay + az * az) / G
        lineas = [f"Jugador {self.jugador}  {self.ident}  perfil: {self.perfil['nombre']}"
                  f"  vibración: {'sí' if self.vibracion_on else 'no'}"
                  + (f"  batería: {self.encontrado.bateria()} %" if self.encontrado and self.encontrado.bateria() is not None else ""),
                  f"  botones : {' '.join(sorted(self.botones)) or '-'}",
                  f"  acel    : x={ax:+4d} y={ay:+4d} z={az:+4d}  |a|={g:4.2f} g"]
        for f in ("volante", "inclinacion", "stick_nunchuk", "ir"):
            v = self.valor_eje(f)
            if v is not None:
                lineas.append(f"  {f:<13}: x={v[0]:+.2f} y={v[1]:+.2f}")
        if "ir" in self.partes:
            puntos = [f"({x},{y})" for x, y in self.ir if x < 1023 and y < 1023]
            lineas.append(f"  IR crudo: {' '.join(puntos) or 'sin puntos (¿barra de sensores encendida?)'}")
        if "nunchuk" in self.partes:
            lineas.append(f"  nunchuk : stick={self.stick_nunchuk} acel={self.acel_nunchuk}")
        if "clasico" in self.partes:
            lineas.append(f"  clásico : izq={self.cc_izq} der={self.cc_der}")
        return "\n".join(lineas)
