#!/usr/bin/env bash
# Instala wiipad.
#
#   ./instalar.sh                 todo: parte de usuario + parte de sistema (pide sudo)
#   ./instalar.sh --usuario       solo lo que no necesita root
#   ./instalar.sh --sistema       solo las reglas udev y uinput (se ejecuta con sudo)
#   ./instalar.sh --sin-vincular  además permite conectar Wiimotes sin vincular (1+2)
#   ./instalar.sh --desinstalar
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"

usuario() {
    echo "== Parte de usuario =="
    mkdir -p "$HOME/.local/bin" "$CONFIG/wiipad" "$CONFIG/systemd/user"
    cat > "$HOME/.local/bin/wiipad" <<EOF
#!/usr/bin/env bash
# lanzador de wiipad (generado por instalar.sh)
PYTHONPATH="$DIR\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m wiipad "\$@"
EOF
    chmod +x "$HOME/.local/bin/wiipad"
    echo "  lanzador: ~/.local/bin/wiipad"
    if [[ ! -f "$CONFIG/wiipad/perfiles.toml" ]]; then
        command cp "$DIR/perfiles.toml" "$CONFIG/wiipad/perfiles.toml"
        echo "  perfiles: $CONFIG/wiipad/perfiles.toml (edítalo a tu gusto)"
    else
        echo "  perfiles: ya existe $CONFIG/wiipad/perfiles.toml, no lo toco"
    fi
    mkdir -p "$HOME/.local/share/applications"
    cat > "$HOME/.local/share/applications/io.github.rrc898.Wiipad.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Wiipad
GenericName=Mando de Wii
Comment=Conecta el mando de la Wii y úsalo como mando de PC
Exec=$HOME/.local/bin/wiipad gui
Icon=input-gaming
Terminal=false
Categories=Game;
Keywords=wii;wiimote;mando;gamepad;nunchuk;
StartupWMClass=io.github.rrc898.Wiipad
EOF
    echo "  aplicación: «Wiipad» en el menú de aplicaciones (o: wiipad gui)"
    ln -sf "$DIR/dolphin/wii-dolphin.sh" "$HOME/.local/bin/wii-dolphin"
    echo "  lanzador de Dolphin con Wiimote real: ~/.local/bin/wii-dolphin"
    command cp -f "$DIR/sistema/wiipad.service" "$CONFIG/systemd/user/wiipad.service"
    systemctl --user daemon-reload
    systemctl --user enable --now wiipad.service
    echo "  servicio: wiipad.service activado (arranca con tu sesión)"
}

sistema() {
    echo "== Parte de sistema (root) =="
    install -m 0644 "$DIR/sistema/65-wiipad.rules" /etc/udev/rules.d/65-wiipad.rules
    echo uinput > /etc/modules-load.d/wiipad.conf
    modprobe uinput || true
    udevadm control --reload
    udevadm trigger --subsystem-match=input --subsystem-match=leds --subsystem-match=misc \
                    --subsystem-match=hidraw
    echo "  reglas udev: /etc/udev/rules.d/65-wiipad.rules"
    # wiimote-modo: pasa los Wiimotes entre hid-wiimote y hid-generic (Dolphin).
    # Sigue necesitando root para ejecutarse (wii-dolphin lo lanza con pkexec).
    install -o root -g root -m 0755 "$DIR/sistema/wiimote-modo" /usr/local/sbin/wiimote-modo
    echo "  wiimote-modo: /usr/local/sbin/wiimote-modo"
    if [[ "${SIN_VINCULAR:-0}" == 1 ]]; then
        # BlueZ >= 5.56 rechaza mandos HID no vinculados (ClassicBondedOnly=true,
        # protección frente a CVE-2020-0556). Los Wiimotes conectados con 1+2 no
        # se vinculan nunca, así que solo funcionan con esto desactivado.
        f=/etc/bluetooth/input.conf
        if grep -q '^ClassicBondedOnly' "$f"; then
            sed -i 's/^ClassicBondedOnly=.*/ClassicBondedOnly=false/' "$f"
        else
            sed -i 's/^\[General\]/[General]\nClassicBondedOnly=false/' "$f"
        fi
        systemctl restart bluetooth
        echo "  BlueZ: ClassicBondedOnly=false (Wiimotes sin vincular permitidos)"
    fi
}

desinstalar() {
    systemctl --user disable --now wiipad.service 2>/dev/null || true
    rm -f "$CONFIG/systemd/user/wiipad.service" "$HOME/.local/bin/wiipad" "$HOME/.local/bin/wii-dolphin" \
          "$HOME/.local/share/applications/io.github.rrc898.Wiipad.desktop"
    systemctl --user daemon-reload
    echo "Quitada la parte de usuario (tus perfiles en $CONFIG/wiipad se conservan)."
    sudo /usr/local/sbin/wiimote-modo kernel 2>/dev/null || true
    sudo rm -f /etc/udev/rules.d/65-wiipad.rules /etc/modules-load.d/wiipad.conf /usr/local/sbin/wiimote-modo
    sudo udevadm control --reload
    echo "Quitadas las reglas udev."
}

case "${1:-}" in
    --usuario) usuario ;;
    --sistema) sistema ;;
    --desinstalar) desinstalar ;;
    ""|--sin-vincular)
        [[ "${1:-}" == --sin-vincular ]] && export SIN_VINCULAR=1
        usuario
        echo
        sudo SIN_VINCULAR="${SIN_VINCULAR:-0}" "$DIR/instalar.sh" --sistema
        echo
        echo "Listo. Ahora:  wiipad conectar   (y pulsa el botón rojo SYNC del Wiimote)"
        ;;
    *) sed -n '2,9p' "$0"; exit 1 ;;
esac
