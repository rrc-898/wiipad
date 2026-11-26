# wiipad

**Use a Nintendo Wii Remote as a native game controller on Linux.** wiipad reads the
Wiimote through the kernel's `hid-wiimote` driver and exposes it through `uinput` as an
Xbox 360 pad, keyboard or mouse (IR pointer or tilt), with Nunchuk, Classic Controller,
rumble, multiplayer and on-controller profile switching. It also serves gyro and
accelerometer data over the DSU (cemuhook) protocol, so Dolphin can aim without a sensor bar.
Pure Python 3.11+, no third-party dependencies, plus a GTK4/libadwaita app.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Linux](https://img.shields.io/badge/Linux-uinput%20%2B%20hid--wiimote-FCC624?logo=linux&logoColor=black)
![GTK4](https://img.shields.io/badge/GTK4-libadwaita-4A86CF)
![License](https://img.shields.io/badge/license-MIT-green)

---

## El mando de la Wii como mando de PC (Linux)

Conecta un Wiimote por Bluetooth y úsalo en cualquier juego de PC: aparece como
un **mando de Xbox 360**, que reconocen Steam, Proton, Wine, SDL y casi todos
los juegos. También puede hacer de **teclado** o de **ratón** (con el puntero
IR o inclinando el mando). Admite **Nunchuk**, **Mando Clásico**, varios jugadores,
**vibración** y **perfiles** que se cambian desde el propio mando.

No tiene dependencias: Python 3.11+ y el driver `hid-wiimote` que ya trae el kernel.
La investigación está en [INVESTIGACION.md](INVESTIGACION.md).

## Instalación (una vez)

```bash
git clone https://github.com/rrc-898/wiipad.git
cd wiipad
./instalar.sh            # parte de usuario + reglas udev (pide la contraseña de sudo)
```

Esto instala el comando `wiipad`, copia los perfiles a `~/.config/wiipad/`,
activa el servicio de usuario `wiipad` (arranca con la sesión) e instala la
regla udev que oculta a los juegos los nodos crudos del Wiimote y permite
encender sus LEDs.

## La aplicación

Abre **Wiipad** desde el menú de aplicaciones (o `wiipad gui`). Tiene cuatro pestañas:

| Pestaña | Qué hace |
|---|---|
| **Mando** | el Wiimote dibujado en vivo (botones, LEDs, vibración), acelerómetro con horizonte artificial, cámara IR, Nunchuk o Mando Clásico, batería, y **lo que recibe el juego** (el mando de Xbox virtual). Desde aquí también se cambia de perfil |
| **Conectar** | emparejar paso a paso (botón «Buscar y emparejar»), y desconectar u olvidar los mandos emparejados |
| **Perfiles** | elegir el perfil activo, ver qué hace cada botón en cada perfil, la vibración, y editar o recargar `perfiles.toml` |
| **Pruebas** | lista que se marca en verde al pulsar cada botón y mover cada sensor, prueba de vibración y LEDs, **calibración guiada** (pulsando A en el Wiimote) y centrado |

La app habla con el servicio por un socket (`$XDG_RUNTIME_DIR/wiipad.sock`): se
puede abrir y cerrar mientras juegas sin cortar nada. El interruptor «Servicio»
de la cabecera lo enciende o lo apaga.

## Uso desde la terminal

```bash
wiipad conectar     # 1ª vez: pulsa el botón rojo SYNC (bajo la tapa de las pilas)
```

Después ya no hace falta: **pulsa cualquier botón del Wiimote y se reconecta
solo**. Al conectarse vibra y se enciende el LED del jugador. Abre el juego y
listo.

| Con el mando | Hace |
|---|---|
| HOME + (+) / HOME + (−) | siguiente / anterior perfil (los LEDs indican el número de perfil y vibra) |
| HOME + 1 | la postura actual pasa a ser el centro del volante y de la inclinación |
| HOME + 2 | activa o desactiva la vibración de los juegos |
| HOME solo | botón Guide (o lo que diga el perfil) |

| Orden | Para qué |
|---|---|
| `wiipad estado` | mandos conectados, modelo, batería, extensión |
| `wiipad monitor` | ver en vivo lo que manda el Wiimote (pausa el servicio mientras tanto) |
| `wiipad calibrar` | asistente: mide el volante, la inclinación y el puntero IR de **tu** mando |
| `wiipad perfiles` | lista y comprueba los perfiles |
| `wiipad ejecutar --ver` | el servicio en primer plano con el estado en vivo |
| `journalctl --user -u wiipad -f` | registro del servicio |

## Perfiles incluidos

| Perfil | Cómo se coge | Para |
|---|---|---|
| `horizontal` | tumbado, cruceta a la izquierda (NES) | plataformas, retro, indies. 2 = A, 1 = X, agitar = Y |
| `volante` | tumbado, girándolo como un volante | carreras. 2 = acelerar (RT), 1 = frenar (LT) |
| `nunchuk` | vertical + Nunchuk | stick del Nunchuk = moverse, puntero IR = cámara, B = RT, Z = LT |
| `raton` | apuntando a la pantalla | puntero IR = ratón, A/B = clic izquierdo/derecho (necesita barra de sensores) |
| `raton_aire` | vertical | **sin barra**: mantén B e inclina para mover el cursor |
| `teclado` | tumbado | juegos que solo admiten teclado: flechas, Z, X, C, Shift |

Y uno más, **`nunchuk_juegos`**, que **se activa solo al enchufar el Nunchuk** (y al
quitarlo vuelve al perfil que hubiera). Pensado para Celeste y Hollow Knight:

| Wiimote solo (`horizontal`, tumbado) | Con Nunchuk (`nunchuk_juegos`, vertical) | Celeste | Hollow Knight |
|---|---|---|---|
| cruceta | stick del Nunchuk | moverse / apuntar el dash | moverse |
| 2 → A | A → A | saltar | saltar |
| 1 → X | gatillo B → X | dash | atacar |
| gatillo B → RT | Z → RT | agarrar | dash |
| A → B | C → B | hablar | foco / hechizo |
| — | ↓ → LT · ↑ → RB · 1 → LB · 2 → Y | diario | superdash · hechizo rápido · mapa · sueño onírico |

El cambio espera 1 s para confirmar (el kernel a veces recrea el Nunchuk) y no se
hace mientras Dolphin usa el mando. Para desactivarlo: `perfil_con_nunchuk = ""`.

**Agitar sin falsos positivos.** Un agitado tiene que ser un vaivén (tirón y frenazo
en sentido contrario en menos de 0,35 s), con picos de más de 1,6 g de aceleración de
la mano, sin contar la gravedad. Un movimiento sin querer, un empujón suelto o inclinar
el mando no cuentan. Cada aparato usa su escala: el Nunchuk lleva otro acelerómetro
(~204 cuentas por g en vez de 104), y antes saltaba con la mitad de fuerza. En los
juegos de Wii (Dolphin), los movimientos de la mano de menos de 0,7 g no le llegan al
juego (solo la gravedad, para inclinar), y los agitados y mandobles pasan enteros. La
gravedad se sigue con el giroscopio, así que inclinar deprisa no se confunde con
agitar. Se ajusta en `perfiles.toml` (`umbral_agitar`, `zona_movimiento_wii`).

**Sin movimiento donde no hace falta.** `horizontal`, `teclado` y `nunchuk_juegos` no
usan gestos, así que wiipad **no enciende el acelerómetro** del Wiimote. El mando solo
manda datos cuando pulsas algo (no ~100 informes por segundo sin parar): menos
tráfico Bluetooth, más pila y ningún «agitar» fantasma por un movimiento brusco. El
acelerómetro se enciende solo con perfiles que lo usan (volante, inclinación,
agitar), con Dolphin (los juegos de Wii sí lo necesitan, igual que el giroscopio) o
con la app gráfica abierta para verlo en vivo.

### Ratón completo con Wiimote + Nunchuk (`raton_nunchuk`)

Para manejar el escritorio sin teclado ni ratón. Se entra y se sale con **HOME + A**
(alterna con el perfil que tuvieras). Los atajos son los de tu Hyprland
(`~/.config/hypr/keybinds.lua`).

| Botón | Toque | Mantener (>0,45 s, vibra al entrar) |
|---|---|---|
| Stick del Nunchuk | mover el cursor (al tope medio segundo: turbo ×2) | — |
| Z (Nunchuk) | clic izquierdo (mantener = arrastrar) | — |
| C (Nunchuk) | clic derecho | — |
| Cruceta ↑↓ / ←→ | scroll vertical / horizontal, una muesca | scroll suave continuo que acelera |
| B (gatillo) | **precisión**: mientras se mantiene, cursor a ×0,3 | — |
| A | Enter | clic central |
| 1 | Escape | cerrar ventana (SUPER+Q) |
| 2 | vista de ventanas (SUPER+TAB) | portapapeles (SUPER+V) |
| + | adelante (ALT+→) | escritorio siguiente (SUPER+U) |
| − | atrás (ALT+←) | escritorio anterior (SUPER+I) |
| HOME | lanzador de apps (SUPER+espacio) | — |

El scroll es de alta resolución (suave en Firefox/Zen, GTK…), y en las combinaciones
el modificador (SUPER, ALT) llega antes que la tecla, en su propio paquete, para que
Hyprland reconozca siempre el atajo. Cualquier perfil puede tener pulsaciones largas
(`[perfil.largo]`), `mod:PRECISION` y scroll horizontal (`mouse:WHEEL_LEFT/RIGHT`).

El **Mando Clásico** funciona siempre como un mando de Xbox completo. Edita
`~/.config/wiipad/perfiles.toml` (está comentado: botones, destinos, ejes) y
reinicia con `systemctl --user restart wiipad`.

## Cosas a saber

- **Puntero IR**: la cámara del Wiimote necesita una fuente infrarroja: la
  barra de la Wii enchufada a la consola, una barra USB (unos 5 €) o una
  DolphinBar. Sin ella, usa `raton_aire` o el volante. La primera vez ejecuta
  `wiipad calibrar` para que el puntero no vaya al revés.
- **Volante o inclinación al revés**: `wiipad calibrar` (o HOME + 1 para
  recentrar sin más).
- **No conecta con 1+2**: usa el botón rojo SYNC. Si aun así quieres usar 1+2,
  `./instalar.sh --sin-vincular` relaja `ClassicBondedOnly` de BlueZ (es menos
  seguro, ver INVESTIGACION.md §2).
- **Juegos de la propia Wii** (Dolphin con el Wiimote real): ver abajo.
- **Desinstalar**: `./instalar.sh --desinstalar`.

## Juegos de Wii en Dolphin (apuntar SIN barra de sensores)

Abre el juego desde el menú o con:

```bash
wii-dolphin "~/ROMs/juego.wbfs"          # modo giroscopio (por defecto)
wii-dolphin --real "~/ROMs/juego.wbfs"   # Wiimote real (si tienes barra de sensores)
```

**Modo giroscopio** (por defecto): Dolphin emula el Wiimote y el Nunchuk y wiipad
le manda por **DSU** (el protocolo «cemuhook», UDP 26760) los botones, el Nunchuk,
el acelerómetro real y el **giroscopio del Motion Plus**. Se apunta girando la
muñeca, como en los juegos de Switch:

- **Al empezar, deja el mando quieto sobre la mesa un par de segundos**: vibra
  cuando ha medido el cero del giroscopio (se guarda para la próxima vez).
- **HOME + 1** recentra el puntero: apunta al centro de la pantalla y púlsalo.
- Si el puntero se desvía hacia un lado, basta llevar el mando hasta el borde:
  Dolphin limita el giro horizontal y se recoloca solo. En vertical lo corrige el
  acelerómetro.
- Agitar el Wiimote (giro de Mario) usa el acelerómetro real; agitar el Nunchuk
  también funciona.
- Mientras Dolphin está conectado, el mando virtual de Xbox se calla (si no, el
  juego recibiría cada pulsación dos veces) y vuelve al cerrar Dolphin.
- wiipad comprueba, mientras juegas, que el giroscopio cuadra con la gravedad que
  mide el acelerómetro, y en la pestaña Mando de la app se ve qué ejes están
  comprobados. Si sospecha que alguno va al revés, lo avisa en el registro, pero no
  lo cambia solo (se cambia en `giro_signos_v2` de `~/.config/wiipad/calibracion.json`).

**Modo real** (`--real`): el juego habla directamente con el mando, como en una
Wii; para apuntar hace falta barra de sensores. Mientras juegas, el mando pasa al
driver genérico del kernel (`wiimote-modo`, pide la contraseña con pkexec): si no,
el driver del Wiimote y el juego configuran el Nunchuk a la vez y el juego no lo ve.

La configuración de Dolphin la escribe `dolphin/configurar_dolphin.py` (guarda
copia de la tuya). Los detalles técnicos, y el fallo de Dolphin que hay que esquivar,
están en INVESTIGACION.md §7.

## Pruebas

```bash
python3 pruebas/prueba_simulada.py   # servicio, perfiles, app, DSU… (no molesta al servicio de verdad)
python3 pruebas/prueba_autosigno.py   # estimador de signos del giroscopio con física sintética
python3 pruebas/prueba_vigilante.py   # partidas largas: sin falsas alarmas y detecta ejes al revés
python3 pruebas/prueba_movimiento.py  # agitar de verdad sí, movimientos sin querer no
```

Crea un Wiimote **simulado** con uinput (mismos dispositivos que `hid-wiimote`),
arranca el servicio y comprueba 69 casos leyendo el mando virtual como lo haría
un juego: todos los perfiles, los combos de HOME, el Nunchuk enchufado en
caliente, el puntero IR, la vibración de ida y vuelta, y la desconexión y
reconexión, el canal de control que usa la app y el servidor DSU para Dolphin. En modo prueba el teclado y el ratón se vuelcan a un fichero, así
que la prueba no pulsa nada en tu escritorio.

## Estructura

```
wiipad/linux_input.py   evdev + uinput con ioctl (Python puro)
wiipad/descubrir.py     encuentra los Wiimotes en sysfs y agrupa sus partes
wiipad/mando.py         estado de un Wiimote + traducción según el perfil
wiipad/servicio.py      bucle principal, varios jugadores, conexión en caliente
wiipad/bluetooth.py     emparejamiento con bluetoothctl
wiipad/calibrar.py      pasos y cálculo de la calibración (los usa la terminal y la app)
wiipad/control.py       socket de control entre el servicio y la app
wiipad/dsu.py           servidor DSU: giroscopio y acelerómetro para Dolphin
dolphin/                configurar_dolphin.py y el lanzador wii-dolphin
wiipad/gui.py           la aplicación (GTK 4 + libadwaita)
perfiles.toml           perfiles por defecto
sistema/                regla udev y servicio de systemd
pruebas/                simulador de Wiimote y prueba de extremo a extremo
```
