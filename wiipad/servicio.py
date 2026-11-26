"""Bucle principal: vigila qué Wiimotes hay, lee sus eventos y atiende la
vibración que piden los juegos. Admite varios mandos (jugador 1..N)."""

import collections
import os
import select
import signal
import sys
import time

from . import control, descubrir, dsu
from .mando import Mando
from .perfiles import cargar_calibracion, cargar_perfiles, guardar_calibracion


class Servicio:
    def __init__(self, config, salidas=True, agarrar=True, ver=False, log=print):
        self.config = config
        self.cal = cargar_calibracion()
        self.salidas = salidas
        self.agarrar = agarrar
        self.ver = ver
        self.registro = collections.deque(maxlen=8)
        self.log = self.registro.append if ver else log
        self.mandos = []          # índice + 1 = número de jugador
        self.corriendo = True
        self.servidor = None
        self.dsu = None

    # ------------------------------------------------------------- control
    def _mando(self, orden):
        n = int(orden.get("jugador", 1))
        if not 1 <= n <= len(self.mandos):
            raise ValueError(f"no hay jugador {n}")
        return self.mandos[n - 1]

    def atender(self, orden):
        """Órdenes que llegan por el socket de control (ver control.py)."""
        que = orden.get("orden")
        if que == "estado" and orden.get("observar") is False:
            # mirar sin «observar»: no enciende sensores (la app en segundo plano, o para
            # comprobar qué hay abierto)
            return {"ok": True, "pid": os.getpid(), "mandos": [m.instantanea() for m in self.mandos]}
        if que == "estado":
            hasta = time.monotonic() + 3.0
            for m in self.mandos:
                if m.observado_hasta < time.monotonic():
                    m.observado_hasta = hasta
                    if m.encontrado:            # abre ya el IR para que se vea en vivo
                        m.sincronizar_partes(m.encontrado)
                m.observado_hasta = hasta
            return {"ok": True, "pid": os.getpid(), "mandos": [m.instantanea() for m in self.mandos]}
        if que == "perfiles":
            return {"ok": True, "ruta": self.config["ruta"], "perfiles": self.config["perfiles"],
                    "calibracion": self.cal}
        if que == "perfil":
            self._mando(orden).cambiar_perfil(0, absoluto=int(orden["indice"]))
        elif que == "vibrar":
            self._mando(orden).vibrar_aviso(float(orden.get("segundos", 0.4)))
        elif que == "leds":
            self._mando(orden).mostrar_leds(int(orden["mascara"]), float(orden.get("segundos", 2.0)))
        elif que == "vibracion":
            m = self._mando(orden)
            if bool(orden["activa"]) != m.vibracion_on:
                m.accion("vibracion")
        elif que == "centrar":
            self._mando(orden).calibrar_reposo()
        elif que == "calibracion":
            self.cal.update(orden["valores"])
            guardar_calibracion(self.cal)
        elif que == "recargar":
            nuevo = cargar_perfiles()
            self.config.clear()
            self.config.update(nuevo)
            for m in self.mandos:
                m.i_perfil %= len(self.config["perfiles"])
            self.log(f"wiipad: perfiles recargados desde {self.config['ruta']}")
        else:
            raise ValueError(f"orden desconocida: {que}")
        return {"ok": True}

    def _jugador_para(self, ident):
        for m in self.mandos:
            if m.ident == ident:
                return m
        for m in self.mandos:     # reutiliza el hueco de un mando desconectado
            if not m.conectado:
                m.ident = ident
                return m
        m = Mando(len(self.mandos) + 1, ident, self.config, self.cal,
                  salidas=self.salidas, agarrar=self.agarrar, log=self.log)
        self.mandos.append(m)
        if self.salidas:
            self.log(f"Jugador {m.jugador}: creado «Wiimote {m.jugador} (mando virtual)» "
                     "y «teclado y raton»")
        return m

    def explorar(self):
        presentes = descubrir.buscar()
        for ident, enc in presentes.items():
            if "nucleo" in enc.partes:
                self._jugador_para(ident).sincronizar_partes(enc)
        for m in self.mandos:
            if m.conectado and m.ident not in presentes:
                m.desconectar()

    def ejecutar(self):
        signal.signal(signal.SIGTERM, lambda *_: setattr(self, "corriendo", False))
        p = self.config["perfiles"]
        self.log(f"wiipad: {len(p)} perfiles ({', '.join(x['nombre'] for x in p)}) "
                 f"desde {self.config['ruta']}")
        self.log("Esperando Wiimotes… (empareja uno con `wiipad conectar`)")
        proxima_exploracion = 0.0
        proxima_vista = 0.0
        if self.salidas:
            try:
                self.servidor = control.Servidor(self.atender)
            except OSError as e:
                self.log(f"(sin canal de control para la interfaz: {e})")
            try:
                self.dsu = dsu.Servidor(log=self.log)
                self.log(f"DSU: servidor en 127.0.0.1:{dsu.PUERTO} (Dolphin: apuntar con el giroscopio)")
            except OSError as e:
                self.log(f"(sin servidor DSU: {e})")
        try:
            while self.corriendo:
                ahora = time.monotonic()
                if ahora >= proxima_exploracion:
                    self.explorar()
                    proxima_exploracion = ahora + 1.0
                mapa = {}
                if self.servidor:
                    for fd in self.servidor.descriptores():
                        mapa[fd] = (None, ("control", None))
                if self.dsu:
                    mapa[self.dsu.fileno()] = (None, ("dsu", None))
                for m in self.mandos:
                    for fd, que in m.descriptores():
                        mapa[fd] = (m, que)
                espera = 0.01 if any(m.necesita_tick() or m.dsu_activo() for m in self.mandos) else 0.25
                if self.ver:
                    espera = min(espera, 0.06)
                try:
                    listos, _, _ = select.select(list(mapa), [], [], espera)
                except (OSError, ValueError):
                    listos = []      # un fd se cerró entre medias: se rehace el mapa
                for fd in listos:
                    m, (tipo, parte) = mapa[fd]
                    if tipo == "control":
                        self.servidor.listo(fd)
                    elif tipo == "dsu":
                        self.dsu.atender(self.mandos)
                    elif tipo == "parte" and parte in m.partes:
                        m.leer(parte)
                    elif tipo == "ff" and m.salidas:
                        m.atender_ff()
                for m in self.mandos:
                    m.tick()
                if self.dsu:
                    self._publicar_dsu(ahora)
                if self.ver and ahora >= proxima_vista:
                    self._pintar()
                    proxima_vista = ahora + 0.06
        except KeyboardInterrupt:
            pass
        finally:
            for m in self.mandos:
                m.cerrar()
            if self.servidor:
                self.servidor.cerrar()
            if self.dsu:
                self.dsu.cerrar()
            if self.ver:
                sys.stdout.write("\n")
            print("\n".join(self.registro) if self.ver else "", end="")
            self.log("wiipad: terminado")

    def _publicar_dsu(self, ahora):
        for slot, m in enumerate(self.mandos[:4]):
            if not self.dsu.activo(slot):
                if m.dsu_hasta:                      # Dolphin se ha ido: vuelve el pad virtual
                    m.dsu_hasta = 0.0
                    if m.encontrado:
                        m.sincronizar_partes(m.encontrado)
                    m.actualizar()
                continue
            if not m.dsu_activo():                   # recién suscrito: abre el Motion Plus
                m.dsu_hasta = ahora + 2.0
                if m.encontrado:
                    m.sincronizar_partes(m.encontrado)
                self.log(f"Jugador {m.jugador}: en Dolphin por DSU (giroscopio para apuntar)")
            m.dsu_hasta = ahora + 2.0
            # se publica en cada informe nuevo y, como mínimo, cada 20 ms
            if m.dsu_sucio or ahora - getattr(m, "dsu_ultimo", 0) > 0.02:
                self.dsu.publicar(slot, m)
                m.dsu_sucio = False
                m.dsu_ultimo = ahora

    def _pintar(self):
        bloques = [m.resumen() for m in self.mandos if m.conectado] or ["(ningún Wiimote conectado)"]
        texto = "\n\n".join(bloques) + "\n\n" + "\n".join(self.registro)
        sys.stdout.write("\x1b[H\x1b[J" + texto + "\n\nCtrl+C para salir\n")
        sys.stdout.flush()
