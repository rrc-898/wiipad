"""Cliente DSU mínimo que se comporta como el de Dolphin (para las pruebas)."""

import socket
import struct
import time
import zlib

CAB = struct.Struct("<4sHHII")
DATOS = struct.Struct("<BBBB6sBB I BBBB BBBB BBBBBBBBBBBB BBhh BBhh Q ffffff")
CAMPOS = ("pad_id estado modelo conexion mac bateria activo contador b1 b2 ps touch lx ly rx ry "
          "pad_w pad_s pad_e pad_n square cross circle triangle r1 l1 r2 l2 "
          "t1a t1i t1x t1y t2a t2i t2x t2y ts ax ay az pitch yaw roll").split()


class ClienteDSU:
    def __init__(self, puerto=26760):
        self.dest = ("127.0.0.1", puerto)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.settimeout(0.3)
        self.uid = 0x1234

    def _mandar(self, tipo, cuerpo):
        datos = struct.pack("<I", tipo) + cuerpo
        pkt = CAB.pack(b"DSUC", 1001, len(datos), 0, self.uid) + datos
        crc = zlib.crc32(pkt) & 0xFFFFFFFF
        self.s.sendto(CAB.pack(b"DSUC", 1001, len(datos), crc, self.uid) + datos, self.dest)

    def recibir(self, espera=0.5):
        """[(tipo, cuerpo)] de los paquetes que lleguen; comprueba tamaño y CRC."""
        fin, out = time.monotonic() + espera, []
        while time.monotonic() < fin:
            try:
                pkt, _ = self.s.recvfrom(2048)
            except socket.timeout:
                continue
            fuente, ver, lon, crc, uid = CAB.unpack_from(pkt)
            assert fuente == b"DSUS" and ver == 1001 and lon + 16 == len(pkt), "cabecera mal"
            assert zlib.crc32(pkt[:8] + b"\0" * 4 + pkt[12:]) & 0xFFFFFFFF == crc, "CRC mal"
            (tipo,) = struct.unpack_from("<I", pkt, 16)
            out.append((tipo, pkt[20:], len(pkt)))
        return out

    def puertos(self):
        self._mandar(0x100001, struct.pack("<i4B", 4, 0, 1, 2, 3))
        return [c for t, c, _ in self.recibir(0.4) if t == 0x100001]

    def suscribir(self, slot=0):
        self._mandar(0x100002, struct.pack("<BB6s", 1, slot, bytes(6)))

    def todos(self, espera=0.3):
        """Todos los paquetes de datos que lleguen en `espera` segundos."""
        return [dict(zip(CAMPOS, DATOS.unpack(c))) for t, c, _ in self.recibir(espera) if t == 0x100002]

    def ultimo(self, espera=0.3):
        """El último paquete de datos como dict (y su tamaño total)."""
        self.suscribir()
        datos = [(c, n) for t, c, n in self.recibir(espera) if t == 0x100002]
        if not datos:
            return None, 0
        c, n = datos[-1]
        return dict(zip(CAMPOS, DATOS.unpack(c))), n
