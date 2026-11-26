"""wiipad — usa el mando de la Wii como mando de PC en Linux.

  wiipad                    arranca el servicio (igual que `wiipad ejecutar`)
  wiipad ejecutar [--ver]   arranca el servicio; --ver muestra el estado en vivo
  wiipad conectar           empareja un Wiimote por Bluetooth (botón rojo SYNC)
  wiipad estado             lista los Wiimotes conectados, batería y extensión
  wiipad monitor            muestra lo que manda el Wiimote, sin crear mandos virtuales
  wiipad calibrar           mide los ejes de tu mando (volante, inclinación, IR)
  wiipad perfiles           lista los perfiles y comprueba el fichero de configuración
  wiipad gui                abre la aplicación gráfica (conectar, ver el mando en vivo, probar, calibrar)
"""

import argparse
import sys

from . import descubrir
from .perfiles import ErrorPerfil, cargar_perfiles


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wiipad", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("orden", nargs="?", default="ejecutar",
                    choices=["ejecutar", "conectar", "estado", "monitor", "calibrar", "perfiles", "gui"])
    ap.add_argument("--perfil", help="perfil con el que empezar")
    ap.add_argument("--config", help="fichero de perfiles (por defecto ~/.config/wiipad/perfiles.toml)")
    ap.add_argument("--ver", action="store_true", help="muestra el estado del mando en vivo")
    a = ap.parse_args(argv)

    try:
        config = cargar_perfiles(a.config)
    except (ErrorPerfil, OSError) as e:
        print(f"Error en los perfiles: {e}", file=sys.stderr)
        return 2
    except Exception as e:  # TOML mal escrito
        print(f"No puedo leer los perfiles: {e}", file=sys.stderr)
        return 2
    if a.perfil:
        if a.perfil not in [p["nombre"] for p in config["perfiles"]]:
            print(f"No existe el perfil «{a.perfil}»", file=sys.stderr)
            return 2
        config["perfil_inicial"] = a.perfil

    if a.orden == "gui":
        from .gui import main as gui
        return gui()
    if a.orden == "ejecutar":
        from .servicio import Servicio
        try:
            Servicio(config, ver=a.ver).ejecutar()
        except PermissionError as e:
            print(f"Sin permiso: {e.filename}. Ejecuta ./instalar.sh (regla udev de uinput).", file=sys.stderr)
            return 1
    elif a.orden == "monitor":
        from .calibrar import servicio_pausado
        from .servicio import Servicio
        with servicio_pausado():
            Servicio(config, salidas=False, agarrar=False, ver=True).ejecutar()
    elif a.orden == "conectar":
        from .bluetooth import conectar
        return 0 if conectar() else 1
    elif a.orden == "calibrar":
        from .calibrar import asistente
        asistente(config)
    elif a.orden == "estado":
        ws = descubrir.buscar()
        if not ws:
            print("No hay Wiimotes conectados. Empareja uno con `wiipad conectar` "
                  "o pulsa un botón de uno ya emparejado.")
        for w in ws.values():
            bat = w.bateria()
            print(f"{w.ident}  modelo: {w.modelo()}  extensión: {w.extension()}  "
                  f"batería: {'?' if bat is None else f'{bat} %'}")
            for parte, ruta in sorted(w.partes.items()):
                print(f"    {parte:<13} {ruta}")
    elif a.orden == "perfiles":
        print(f"Perfiles en {config['ruta']} (HOME + / HOME − para cambiar):")
        for i, p in enumerate(config["perfiles"], 1):
            marca = "*" if p["nombre"] == config["perfil_inicial"] else " "
            print(f" {marca}{i}. {p['nombre']:<14} {p['descripcion']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
