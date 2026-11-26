#!/usr/bin/env bash
# Abre un juego de Wii en Dolphin con tu Wiimote.
#
#   wii-dolphin "ruta/al/juego.wbfs"          modo giroscopio (por defecto)
#   wii-dolphin --real "ruta/al/juego.wbfs"   modo «Wii Remote real» (con barra de sensores)
#   wii-dolphin                               abre Dolphin sin juego
#
# Modo giroscopio: Dolphin emula el Wiimote y el Nunchuk y wiipad le manda por
# DSU los botones, el Nunchuk, el acelerómetro y el giroscopio del Motion Plus:
# se apunta girando la muñeca, sin barra de sensores. HOME + 1 recentra el
# puntero (apunta al centro de la pantalla al pulsarlo).
#
# Modo real: el juego habla a solas con el mando. Para eso el Wiimote pasa al
# driver genérico del kernel mientras juegas (wiimote-modo, con pkexec o sudo).
set -u

DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
MODO_JUEGO=giroscopio
if [[ "${1:-}" == --real ]]; then MODO_JUEGO=real; shift; fi
JUEGO="${1:-}"
MODO=/usr/local/sbin/wiimote-modo

avisar() { command -v notify-send >/dev/null && notify-send -a Dolphin -i input-gaming "$@" || true; }
hay_wiimote() { compgen -G "/sys/bus/hid/drivers/$1/0005:057E:03*" >/dev/null; }

if flatpak ps --columns=application 2>/dev/null | grep -q '^org.DolphinEmu.dolphin-emu$'; then
    avisar "Dolphin ya está abierto" "Ciérralo antes de abrir otro juego."
    exit 1
fi

if [[ -x $MODO ]] && sudo -n "$MODO" estado >/dev/null 2>&1; then
    COMO=(sudo -n "$MODO")
else
    COMO=(pkexec "$MODO")
fi

python3 "$DIR/configurar_dolphin.py" --modo "$MODO_JUEGO" --silencioso

if [[ $MODO_JUEGO == giroscopio ]]; then
    # wiipad tiene que tener el mando: (re)arrancado, para que lleve la última
    # versión del programa, y con el Wiimote en hid-wiimote
    systemctl --user restart wiipad
    if hay_wiimote hid-generic && [[ -x $MODO ]]; then
        "${COMO[@]}" kernel >/dev/null || true
    fi
    avisar "Wiimote (giroscopio)" "Pulsa un botón del mando si no está encendido. Déjalo quieto un segundo sobre la mesa para calibrar el giroscopio (vibra). HOME + 1 recentra el puntero."
else
    if [[ ! -x $MODO ]]; then
        avisar "Wiimote" "Falta wiimote-modo: sudo ./instalar.sh --sistema (en la carpeta de wiipad)"
        exit 1
    fi
    if ! hay_wiimote wiimote; then
        avisar "Wiimote" "Pulsa cualquier botón del mando para conectarlo…"
        for _ in $(seq 60); do hay_wiimote wiimote && break; sleep 1; done
    fi
    "${COMO[@]}" dolphin >/dev/null ||
        avisar "Wiimote" "No se pudo soltar el mando del driver del kernel: el Nunchuk puede fallar."
fi

# SYSCONF.IPL.LNG=4 → la Wii en español (el juego sale en español si lo incluye)
ARGS=(-C SYSCONF.IPL.LNG=4)
if [[ -n "$JUEGO" ]]; then
    # -b: Dolphin se cierra al parar la emulación (Esc)
    flatpak run org.DolphinEmu.dolphin-emu -b -C Dolphin.Display.Fullscreen=True "${ARGS[@]}" -e "$JUEGO" &
else
    flatpak run org.DolphinEmu.dolphin-emu "${ARGS[@]}" &
fi
DOLPHIN=$!

# Modo real con sudo sin contraseña: un Wiimote que se conecte con Dolphin ya
# abierto también se suelta del driver en cuanto aparece.
VIGIA=
if [[ $MODO_JUEGO == real && ${COMO[0]} == sudo ]]; then
    ( while kill -0 "$DOLPHIN" 2>/dev/null; do
          hay_wiimote wiimote && "${COMO[@]}" dolphin >/dev/null 2>&1
          sleep 1
      done ) &
    VIGIA=$!
fi

wait "$DOLPHIN"
[[ -n $VIGIA ]] && kill "$VIGIA" 2>/dev/null
if [[ $MODO_JUEGO == real ]]; then
    "${COMO[@]}" kernel >/dev/null 2>&1 || true
fi
