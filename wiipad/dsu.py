"""Servidor DSU («cemuhook», UDP 26760): manda a Dolphin el Wiimote con su
acelerómetro y el giroscopio del Motion Plus, para APUNTAR CON EL GIROSCOPIO
sin barra de sensores.

Protocolo y conversiones sacados del código de Dolphin 2503
(InputCommon/ControllerInterface/DualShockUDPClient):

- Paquetes con cabecera «DSUS», versión 1001, CRC32 de todo el paquete con el
  campo crc a 0. El de datos de mando mide 100 bytes.
- Dolphin convierte (ver DualShockUDPClient.cpp e IMUAccelerometer/IMUGyroscope):
      acelerómetro del Wiimote (m/s²) = g · ( ax, −az, −ay )
      velocidad angular (rad/s)       = −( pitch, roll, yaw )
- El kernel entrega el Motion Plus como ABS_RX/RY/RZ = yaw, roll, pitch
  (k = 8192·9/440 cuentas por °/s), y la ω interna de Dolphin va al revés que
  esos datos en yaw y pitch (mando.BASE_GIRO; ver el comentario allí).

Así que:
      ax =  X/104   ay = −Z/104   az = −Y/104      (cuentas del kernel; 104 = 1 g en Dolphin)
      pitch, roll, yaw del paquete = −ω de Dolphin  (mando.giro_dolphin())
"""

import os
import random
import socket
import struct
import time
import zlib

# WIIPAD_DSU_PUERTO: las pruebas usan otro puerto, para que un Dolphin abierto
# no se conecte al servicio de pruebas (y reciba un mando simulado)
PUERTO = int(os.environ.get("WIIPAD_DSU_PUERTO", "26760"))
VERSION = 1001
G_CUENTAS = 104.0                 # ACCEL_ONE_G − ACCEL_ZERO_G de Dolphin, << 2
# Dolphin 2503 tiene un fallo en ComplementaryFilter (Dynamics.cpp): si la gravedad
# medida es EXACTAMENTE paralela a la que espera (mando plano y quieto, p. ej.
# (0, 0, 104) cuentas) y solo se gira en horizontal, normaliza un producto
# vectorial nulo → NaN, y el puntero desaparece para siempre (ni recentrando).
# Medio diezmilésimo de g en cada eje lo evita y no cambia nada: una cuenta
# del acelerómetro son 0,0096 g y Dolphin redondea a cuentas enteras.
ANTI_NAN_G = 5e-5
GIRO_CUENTAS = 8192 * 9 / 440     # cuentas del kernel por °/s (~167.56)

T_VERSION, T_PUERTOS, T_DATOS = 0x100000, 0x100001, 0x100002
CABECERA = struct.Struct("<4sHHII")             # origen, versión, longitud, crc, id
PUERTO_INFO = struct.Struct("<BBBB6sB")          # id, estado, modelo, conexión, mac, batería
DATOS = struct.Struct("<BBBB6sBB I BBBB BBBB BBBBBBBBBBBB BBhh BBhh Q ffffff")
assert CABECERA.size + 4 + DATOS.size == 100

# Botones del Wiimote → nombres DSU que usa el perfil de Dolphin (configurar_dolphin.py)
ANALOGICOS = {  # nombre DSU: índice dentro del bloque de 12 analógicos
    "Pad W": 0, "Pad S": 1, "Pad E": 2, "Pad N": 3, "Square": 4, "Cross": 5,
    "Circle": 6, "Triangle": 7, "R1": 8, "L1": 9, "R2": 10, "L2": 11,
}
BOTON_DSU = {
    "A": "Cross", "B": "R2", "1": "Square", "2": "Triangle", "MENOS": "Share",
    "MAS": "Options", "HOME": "PS", "ARRIBA": "Pad N", "ABAJO": "Pad S",
    "IZQUIERDA": "Pad W", "DERECHA": "Pad E", "C": "L1", "Z": "L2",
    "AGITAR_NUNCHUK": "Touch Button", "RECENTRAR": "Circle",
}


def _bateria(pct):
    if pct is None:
        return 0x00
    return 0x05 if pct >= 90 else 0x04 if pct >= 60 else 0x03 if pct >= 30 else 0x02 if pct >= 10 else 0x01


def _mac(ident):
    try:
        b = bytes(int(x, 16) for x in ident.split(":"))
        if len(b) == 6:
            return b
    except ValueError:
        pass
    return bytes(6)


class Servidor:
    def __init__(self, log=print, direccion=("127.0.0.1", PUERTO)):
        self.log = log
        self.uid = random.getrandbits(32)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(direccion)
        self.sock.setblocking(False)
        self.suscritos = {}      # (ip, puerto) -> {slot: caduca}
        self.contador = [0] * 4
        self.avisado = False

    def fileno(self):
        return self.sock.fileno()

    # --------------------------------------------------------------- envío
    def _paquete(self, tipo, cuerpo):
        datos = struct.pack("<I", tipo) + cuerpo
        sin_crc = CABECERA.pack(b"DSUS", VERSION, len(datos), 0, self.uid) + datos
        crc = zlib.crc32(sin_crc) & 0xFFFFFFFF
        return CABECERA.pack(b"DSUS", VERSION, len(datos), crc, self.uid) + datos

    def _enviar(self, destino, tipo, cuerpo):
        try:
            self.sock.sendto(self._paquete(tipo, cuerpo), destino)
        except OSError:
            pass

    @staticmethod
    def _info_puerto(slot, mando):
        if mando is None or not mando.conectado:
            return PUERTO_INFO.pack(slot, 0, 0, 0, bytes(6), 0)
        e = mando.encontrado
        return PUERTO_INFO.pack(slot, 2, 2, 2, _mac(mando.ident), _bateria(e.bateria() if e else None))

    # ------------------------------------------------------------ recepción
    def atender(self, mandos):
        """Lee las peticiones de los clientes (Dolphin)."""
        while True:
            try:
                datos, origen = self.sock.recvfrom(1024)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                return
            if len(datos) < CABECERA.size + 4 or datos[:4] != b"DSUC":
                continue
            fuente, _ver, _lon, crc, _uid = CABECERA.unpack_from(datos)
            sin_crc = datos[:8] + b"\0\0\0\0" + datos[12:]
            if zlib.crc32(sin_crc) & 0xFFFFFFFF != crc:
                continue
            (tipo,) = struct.unpack_from("<I", datos, CABECERA.size)
            cuerpo = datos[CABECERA.size + 4:]
            if tipo == T_VERSION:
                self._enviar(origen, T_VERSION, struct.pack("<H2x", VERSION))
            elif tipo == T_PUERTOS and len(cuerpo) >= 4:
                (n,) = struct.unpack_from("<i", cuerpo)
                for slot in cuerpo[4:4 + max(0, min(n, 4))]:
                    m = mandos[slot] if slot < len(mandos) else None
                    self._enviar(origen, T_PUERTOS, self._info_puerto(slot, m) + b"\0")
            elif tipo == T_DATOS and len(cuerpo) >= 8:
                bandera, slot = cuerpo[0], cuerpo[1]
                slots = range(4) if bandera == 0 else [slot] if bandera & 1 else range(4)
                caduca = time.monotonic() + 5.0
                sub = self.suscritos.setdefault(origen, {})
                for s in slots:
                    sub[s] = caduca
                if not self.avisado:
                    self.avisado = True
                    self.log(f"DSU: cliente conectado desde {origen[0]}:{origen[1]} (Dolphin)")

    def activo(self, slot):
        """¿Hay algún cliente pidiendo datos de este jugador (0..3)?"""
        ahora = time.monotonic()
        for origen in list(self.suscritos):
            vivos = {s: t for s, t in self.suscritos[origen].items() if t > ahora}
            if vivos:
                self.suscritos[origen] = vivos
            else:
                del self.suscritos[origen]
                if not self.suscritos:
                    self.avisado = False
                    self.log("DSU: el cliente se ha ido")
        return any(slot in sub for sub in self.suscritos.values())

    def publicar(self, slot, mando):
        """Manda el estado del mando a quien lo haya pedido."""
        destinos = [o for o, sub in self.suscritos.items() if slot in sub]
        if not destinos:
            return
        self.contador[slot] = (self.contador[slot] + 1) & 0xFFFFFFFF
        cuerpo = cuerpo_datos(slot, mando, self.contador[slot])
        for d in destinos:
            self._enviar(d, T_DATOS, cuerpo)

    def cerrar(self):
        self.sock.close()


def cuerpo_datos(slot, mando, contador):
    """Los 96 bytes que siguen a la cabecera de un paquete de datos."""
    activos = mando.activos_dsu()
    conectado = mando.conectado
    e = mando.encontrado
    info = Servidor._info_puerto(slot, mando)
    pid, estado, modelo, conexion, mac, bat = PUERTO_INFO.unpack(info)

    analog = [0] * 12
    estados1 = 0
    ps = touch = 0
    for boton in activos:
        nombre = BOTON_DSU.get(boton)
        if nombre in ANALOGICOS:
            analog[ANALOGICOS[nombre]] = 255
        elif nombre == "Share":
            estados1 |= 0x01
        elif nombre == "Options":
            estados1 |= 0x08
        elif nombre == "PS":
            ps = 1
        elif nombre == "Touch Button":
            touch = 1
    # en la cabecera del DS4: bits de cruceta y botones (Dolphin usa los analógicos)
    for nombre, bit in (("Pad W", 0x80), ("Pad S", 0x40), ("Pad E", 0x20), ("Pad N", 0x10)):
        if analog[ANALOGICOS[nombre]]:
            estados1 |= bit
    estados2 = 0
    for nombre, bit in (("Square", 0x80), ("Cross", 0x40), ("Circle", 0x20), ("Triangle", 0x10),
                        ("R1", 0x08), ("L1", 0x04), ("R2", 0x02), ("L2", 0x01)):
        if analog[ANALOGICOS[nombre]]:
            estados2 |= bit

    lx = ly = 128
    v = mando.valor_eje("stick_nunchuk")
    if v is not None:
        lx = max(0, min(255, round(128 + v[0] * 127)))
        ly = max(0, min(255, round(128 + v[1] * 127)))      # «y invertida»: arriba = 255

    x, y, z = mando.acel_para_wii()
    wx, wy, wz = mando.giro_dolphin()   # ω de Dolphin en °/s: pitch, roll, yaw
    return DATOS.pack(
        pid, estado, modelo, conexion, mac, bat, 1 if conectado else 0,
        contador,
        estados1, estados2, ps, touch,
        lx, ly, 128, 128,
        *analog,
        0, 0, 0, 0, 0, 0, 0, 0,                       # dos toques inactivos
        int(time.monotonic() * 1e6),
        x / G_CUENTAS + ANTI_NAN_G, -z / G_CUENTAS + ANTI_NAN_G, -y / G_CUENTAS + ANTI_NAN_G,
        -wx, -wz, -wy,                                # pitch, yaw, roll (orden del paquete)
    )
