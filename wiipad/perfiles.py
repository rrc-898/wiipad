"""Carga de perfiles (TOML) y de la calibración (JSON)."""

import json
import os
import tomllib

from . import codigos as C

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR_CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "wiipad")
FICHERO_PERFILES = os.path.join(DIR_CONFIG, "perfiles.toml")
FICHERO_CALIBRACION = os.path.join(DIR_CONFIG, "calibracion.json")
PERFILES_DEFECTO = os.path.join(RAIZ, "perfiles.toml")

FUENTES_BOTON = {"ARRIBA", "ABAJO", "IZQUIERDA", "DERECHA", "A", "B", "1", "2",
                 "MAS", "MENOS", "HOME", "C", "Z", "AGITAR", "AGITAR_NUNCHUK"}
FUENTES_EJE = {"stick_nunchuk", "inclinacion", "volante", "ir"}
PAD_BOTONES = {"A", "B", "X", "Y", "LB", "RB", "LT", "RT", "BACK", "START",
               "GUIDE", "L3", "R3", "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT"}
RATON_BOTONES = {"LEFT", "RIGHT", "MIDDLE", "WHEEL_UP", "WHEEL_DOWN", "WHEEL_LEFT", "WHEEL_RIGHT"}
ACCIONES = {"siguiente_perfil", "perfil_anterior", "calibrar", "vibracion", "alternar_raton"}
MODIFICADORES = {"PRECISION"}     # mientras se mantiene: cursor lento para afinar

OPCIONES_DEFECTO = {
    "zona_muerta": 0.12,         # fracción del recorrido que se ignora en sticks
    "angulo_max": 35.0,          # grados de inclinación para llegar al tope
    "umbral_agitar": 1.6,        # g de la MANO (sin gravedad) en el tirón y en el frenazo de un agitado
    "velocidad_raton": 1400.0,   # px/s con el stick o la inclinación a tope
    "sensibilidad_ir": 1600.0,   # px que recorre el ratón de borde a borde con el IR
    "ganancia_ir_stick": 1.6,    # cuánto mueve el stick el puntero IR
    "embrague": "",              # botón que hay que mantener para que la inclinación mueva el ratón
    "precision": 0.3,            # velocidad del cursor mientras se mantiene mod:PRECISION
    "turbo": 2.0,                # con el stick al tope medio segundo, el cursor acelera hasta ×turbo
    "largo_s": 0.45,             # segundos para que una pulsación cuente como «larga»
}

CALIBRACION_DEFECTO = {
    "volante_cero": 0.0, "volante_signo": 1,
    "cabeceo_cero": 0.0, "cabeceo_signo": 1,
    "alabeo_cero": 0.0, "alabeo_signo": 1,
    # IR: lectura cruda al apuntar a la esquina superior izquierda (x1, y1) y a
    # la inferior derecha (x2, y2) de la pantalla. Se rellena con `wiipad calibrar`.
    "ir_x1": 900, "ir_x2": 124, "ir_y1": 668, "ir_y2": 100,
    # Giroscopio para Dolphin (DSU): corrección de signo de (pitch, roll, yaw) sobre
    # el convenio base (mando.BASE_GIRO). La ajusta sola la comprobación con la
    # gravedad (AutoSigno); −1 invierte ese eje. («giro_signos», sin _v2, era de una
    # versión con otro convenio base y ya no se usa.)
    "giro_signos_v2": [1, 1, 1],
    # Si es true, la comprobación con la gravedad corrige sola un eje que vea al revés;
    # si es false (por defecto), solo avisa en el registro y en la app.
    "giro_autocorregir": False,
}


class ErrorPerfil(Exception):
    pass


def _validar_destino(d, donde):
    destinos = d if isinstance(d, list) else [d]
    for x in destinos:
        if not isinstance(x, str) or ":" not in x:
            raise ErrorPerfil(f"{donde}: destino '{x}' no válido (ej. 'pad:A', 'key:SPACE')")
        tipo, nombre = x.split(":", 1)
        ok = {"pad": nombre in PAD_BOTONES,
              "key": hasattr(C, "KEY_" + nombre),
              "mouse": nombre in RATON_BOTONES,
              "mod": nombre in MODIFICADORES,
              "accion": nombre in ACCIONES}.get(tipo)
        if not ok:
            raise ErrorPerfil(f"{donde}: destino '{x}' no existe")
    return destinos


def _validar_eje(d, donde):
    if d in ("pad:STICK_IZQ", "pad:STICK_DER", "pad:DPAD", "raton"):
        return d
    if d.startswith("teclas:"):
        teclas = d.split(":", 1)[1].split(",")
        if len(teclas) == 4 and all(hasattr(C, "KEY_" + t.strip()) for t in teclas):
            return d
    raise ErrorPerfil(f"{donde}: destino de eje '{d}' no válido "
                      "(pad:STICK_IZQ, pad:STICK_DER, pad:DPAD, raton, teclas:ARRIBA,ABAJO,IZQ,DER)")


def cargar_perfiles(ruta=None):
    ruta = ruta or (FICHERO_PERFILES if os.path.exists(FICHERO_PERFILES) else PERFILES_DEFECTO)
    with open(ruta, "rb") as f:
        datos = tomllib.load(f)
    general = datos.get("general", {})
    base_opc = {**OPCIONES_DEFECTO, **{k: v for k, v in general.items() if k in OPCIONES_DEFECTO}}
    perfiles = []
    for p in datos.get("perfil", []):
        nombre = p.get("nombre") or f"perfil{len(perfiles) + 1}"
        botones = {}
        for fuente, destino in p.get("botones", {}).items():
            if fuente not in FUENTES_BOTON:
                raise ErrorPerfil(f"[{nombre}] botón '{fuente}' no existe; válidos: {sorted(FUENTES_BOTON)}")
            botones[fuente] = _validar_destino(destino, f"[{nombre}] {fuente}")
        largo = {}
        for fuente, destino in p.get("largo", {}).items():
            if fuente not in FUENTES_BOTON or fuente == "HOME":
                raise ErrorPerfil(f"[{nombre}] pulsación larga: botón '{fuente}' no válido")
            largo[fuente] = _validar_destino(destino, f"[{nombre}] largo {fuente}")
        ejes = {}
        for fuente, destino in p.get("ejes", {}).items():
            if fuente not in FUENTES_EJE:
                raise ErrorPerfil(f"[{nombre}] eje '{fuente}' no existe; válidos: {sorted(FUENTES_EJE)}")
            ejes[fuente] = _validar_eje(destino, f"[{nombre}] {fuente}")
        perfiles.append({
            "nombre": nombre,
            "descripcion": p.get("descripcion", ""),
            "botones": botones,
            "largo": largo,
            "ejes": ejes,
            "opciones": {**base_opc, **p.get("opciones", {})},
        })
    if not perfiles:
        raise ErrorPerfil(f"{ruta} no define ningún [[perfil]]")
    nombres = [p["nombre"] for p in perfiles]
    con_nunchuk = general.get("perfil_con_nunchuk", "")
    if con_nunchuk and con_nunchuk not in nombres:
        raise ErrorPerfil(f"perfil_con_nunchuk = «{con_nunchuk}» no es ningún perfil ({', '.join(nombres)})")
    return {
        "ruta": ruta,
        "perfil_con_nunchuk": con_nunchuk,
        "perfil_raton": general.get("perfil_raton", ""),
        "zona_movimiento_wii": float(general.get("zona_movimiento_wii", 0.7)),
        "perfil_inicial": general.get("perfil_inicial", perfiles[0]["nombre"]),
        "vibracion": general.get("vibracion", True),
        "leds": general.get("leds", True),
        "perfiles": perfiles,
    }


def cargar_calibracion():
    cal = dict(CALIBRACION_DEFECTO)
    try:
        with open(FICHERO_CALIBRACION) as f:
            cal.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cal


def guardar_calibracion(cal):
    os.makedirs(DIR_CONFIG, exist_ok=True)
    with open(FICHERO_CALIBRACION, "w") as f:
        json.dump(cal, f, indent=2)
