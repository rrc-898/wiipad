# El mando de la Wii (Wii Remote / Wiimote): investigación

Notas reunidas para construir `wiipad`. Lo marcado con ✔ se comprobó en este
ordenador (Fedora 44, kernel 7.1.8, BlueZ 5.87) o en el código fuente del
kernel; el resto viene de la documentación citada al final.

## 1. Hardware

| Pieza | Detalle |
|---|---|
| Modelos | **RVL-CNT-01** (original, 2006) y **RVL-CNT-01-TR** (Wii Remote Plus, 2010, con Motion Plus integrado). El kernel los distingue por el nombre Bluetooth ✔ |
| Radio | SoC Broadcom **BCM2042**, Bluetooth clásico (BR/EDR), perfil **HID**. Canal de control PSM 0x11, de datos PSM 0x13 |
| Acelerómetro | Analog Devices **ADXL330**, 3 ejes, ±3 g. 10 bits en X, 9 en Y y Z. Reposo ≈ 0x200; 1 g ≈ 100 cuentas |
| Cámara IR | Cámara de 128×96 con procesado propio (PixArt): sigue **hasta 4 puntos** con subpíxel ×8 → **1024×768**. Campo de visión de unos 33°×23° |
| Barra de sensores | **No envía datos**: son dos grupos de LEDs infrarrojos separados unos 20 cm. Basta cualquier fuente IR (una barra USB de 5 €, dos velas…) |
| Botones | Cruceta, A, B (gatillo), 1, 2, +, −, HOME, POWER y el botón rojo **SYNC** bajo la tapa |
| Salidas | 4 LEDs azules, motor de vibración (on/off, 35 mA), altavoz de 21 mm (ADPCM de 4 bits o PCM de 8 bits) |
| Memoria | EEPROM de 16 KiB (0x1700 bytes para el usuario: Miis y calibración) |
| Extensiones | Puerto I²C con identificación: Nunchuk, Mando Clásico (y Pro), Motion Plus, guitarra, batería, tocadiscos… |
| Alimentación | 2 pilas AA |

## 2. Emparejamiento Bluetooth

- El Wiimote **no admite SSP** (emparejamiento seguro moderno). Usa el PIN
  antiguo, que es una dirección Bluetooth **escrita al revés en binario**:
  - con el botón rojo **SYNC** → la dirección **del ordenador**. Así queda
    *vinculado*: el mando recuerda al ordenador y luego **se reconecta solo al
    pulsar cualquier botón**;
  - con **1+2** → modo «invitado», PIN = dirección del propio mando, y **no se
    vincula**.
- BlueZ trae el plugin **wiimote**, que calcula ese PIN solo. ✔ Está en
  `bluetoothd` de Fedora («Forcing fixed pin on detected wiimote»).
- Desde BlueZ 5.56, `ClassicBondedOnly=true` (por defecto) **rechaza los
  dispositivos HID no vinculados** (protección frente a CVE-2020-0556). Por eso
  con 1+2 suele fallar. Hay dos salidas: vincular con SYNC (lo recomendado) o
  poner `ClassicBondedOnly=false` en `/etc/bluetooth/input.conf` (`instalar.sh --sin-vincular`).
- El modo visible dura unos 20 s (LEDs parpadeando).
- Algunos Wii Remote Plus fallan con `br-connection-create-socket`. Suele ser
  cosa de cada unidad; probar otra vez con SYNC.

## 3. El driver del kernel: `hid-wiimote` ✔

Está en Linux desde la 3.1, escrito por David Herrmann
(`drivers/hid/hid-wiimote-{core,modules}.c`). Al conectarse, el mando se
convierte en **varios dispositivos `/dev/input/eventN`**, todos hijos del mismo
dispositivo HID `0005:057E:0306.XXXX`:

| Dispositivo | Eventos (códigos exactos del código fuente) |
|---|---|
| `Nintendo Wii Remote` | `KEY_UP/DOWN/LEFT/RIGHT` (cruceta), `KEY_NEXT` (+), `KEY_PREVIOUS` (−), `BTN_1`, `BTN_2`, `BTN_A`, `BTN_B`, `BTN_MODE` (HOME), **`FF_RUMBLE`** |
| `… Accelerometer` | `ABS_RX/RY/RZ` en −500..500 (valor bruto − 0x200), fuzz 2 |
| `… IR` | 4 puntos: `ABS_HAT0X..HAT3Y`, X 0..1023, Y 0..767; **1023 = punto no visto** |
| `… Nunchuk` | `BTN_C`, `BTN_Z`, stick `ABS_HAT0X/Y` ±120, acelerómetro `ABS_RX/RY/RZ` |
| `… Classic Controller` | `BTN_A/B/X/Y`, `BTN_TL/TR` (L/R), `BTN_TL2/TR2` (ZL/ZR), +/−/HOME como en el núcleo, sticks `ABS_HAT1X/Y` y `HAT2X/Y`, gatillos analógicos `HAT3X/Y` |
| `… Motion Plus` | giroscopio `ABS_RX/RY/RZ` ±16000 |
| `… Balance Board`, `… Pro Controller`, `… Guitar`, `… Drums`, `… Turntable` | sus propios mapas |

Otros detalles útiles:

- La cámara IR y el acelerómetro **solo se encienden cuando alguien abre su
  nodo** (`open()` en el driver), así que no abrir el IR ahorra pilas.
- LEDs en `/sys/class/leds/<hid>:blue:p0..p3/brightness`; batería en
  `power_supply/wiimote_battery_<hid>/capacity`; la extensión enchufada en el
  fichero `extension` y el modelo en `devtype` (bajo el dispositivo HID).
- Al enchufar o quitar el Nunchuk aparece o desaparece su dispositivo **en
  caliente**.
- Parámetro del módulo `dpad_as_analog` (la cruceta como eje).
- **El núcleo de input no reenvía valores repetidos**: si el mando está quieto,
  no llegan eventos del acelerómetro. (Esto rompió el primer filtro paso bajo de
  `wiipad`; ver §6.)

### El problema que hay que resolver ✔

udev clasifica **todos** esos nodos como `ID_INPUT_JOYSTICK=1`, y el núcleo
además como teclado (por las teclas de flecha). Resultado sin ningún programa:

1. Los juegos ven varios «joysticks» raros (botones, acelerómetro, IR) con un
   mapeo que no sigue ningún estándar, así que casi ningún juego funciona bien.
2. La cruceta mueve el escritorio como si fueran las flechas del teclado.

## 4. Software que ya existe

| Proyecto | Qué es | Estado |
|---|---|---|
| **hid-wiimote** (kernel) | Driver oficial | Mantenido, es la base de todo |
| **xwiimote** (dvdhrm) | Biblioteca + herramientas (`xwiishow`) sobre hid-wiimote; driver X11 | Sin actividad; no está en Fedora |
| **cwiid / wminput** | Mapeador antiguo con su propia pila Bluetooth | Abandonado; la Arch Wiki recomienda no usarlo |
| **WiiWill** (Go) | Mapeador sencillo a mando | Última versión de 2023 |
| **hid-wiimote-plus** (dkosmari) | Fork del módulo con más opciones | Módulo externo (DKMS) |
| **SDL** (≥ 2.26 / 3.2) | Driver HIDAPI propio para Wii (`SDL_JOYSTICK_HIDAPI_WII`) | **Desactivado por defecto** (choca con la DolphinBar) y necesita acceso a hidraw |
| **Dolphin** | Emulador de GameCube/Wii; usa Wiimotes reales («Real Wii Remote» o *Bluetooth passthrough*) | Para jugar a juegos **de Wii** es lo mejor; no sirve para juegos de PC |
| **Mayflash DolphinBar** | Barra de sensores USB con Bluetooth propio; 4 modos (ratón, mando, «emulador de Wiimote» para Dolphin) | Hardware de unos 25 €; resuelve la barra IR |
| **Steam Input** | No reconoce el Wiimote de forma nativa; sí el mando virtual que crea `wiipad` | — |

En Windows se usan TouchMote, WiinUSoft o DS4Windows con WiimoteHook. En
Linux no había nada mantenido que hiciera lo mismo: de ahí `wiipad`.

## 5. Cómo funciona `wiipad`

```
Wiimote ──Bluetooth──▶ BlueZ ──▶ hid-wiimote ──▶ /dev/input/eventN (botones, acel, IR, Nunchuk…)
                                                     │  EVIOCGRAB (en exclusiva)
                                                     ▼
                                        wiipad (Python, sin dependencias)
                                         · perfil activo (TOML)
                                         · gestos: volante, inclinación, agitar, puntero IR
                                                     │  /dev/uinput
                       ┌─────────────────────────────┴──────────────────────────┐
                       ▼                                                        ▼
     «Wiimote N (mando virtual)»                                  «Wiimote N (teclado y raton)»
     identidad Xbox 360 (045e:028e): SDL, Steam,                  para juegos sin soporte de mando
     Proton y Wine lo reconocen sin configurar nada               y para usarlo como ratón
                       │
                       └── la vibración que pide el juego vuelve al Wiimote (FF_RUMBLE)
```

- Habla con el kernel por `ioctl` en Python puro (no hace falta compilar
  python-evdev ni instalar `python3-devel`). Los tamaños de las estructuras
  (`input_event` 24 B, `ff_effect` 48 B, `uinput_setup` 92 B,
  `uinput_ff_upload` 104 B) y los números de ioctl se comprobaron con un
  programa en C contra las cabeceras del kernel ✔.
- **Agarra** (`EVIOCGRAB`) los nodos crudos para que el escritorio no reciba
  las flechas, y la regla udev los oculta a los juegos.
- **Varios mandos**: jugador 1..N, con su LED; si un mando se desconecta y otro
  se conecta, reutiliza el hueco (el juego no pierde el mando virtual).
- Los signos de los ejes del acelerómetro y de la cámara dependen del montaje de
  los chips, y la documentación no los aclara, así que `wiipad calibrar` los
  **mide** con el mando real en lugar de suponerlos.

## 6. Cosas aprendidas por el camino

- Un filtro paso bajo que avanza «por evento» no sirve con evdev: como el
  kernel descarta los valores repetidos, al dejar el mando quieto el filtro se
  quedaba al 35 % del camino (el volante no volvía al centro). El kernel ya
  filtra el temblor (`fuzz=2`), así que `wiipad` usa el valor directo.
- **BlueZ crea el mando con UHID**: el dispositivo HID no cuelga del adaptador
  Bluetooth sino de `/sys/devices/virtual/misc/uhid/0005:057E:0330.XXXX`. La
  primera versión daba por hecho que todo lo que estuviera en `/virtual/` era el
  simulador de pruebas, y partió un Wiimote real en 4 «mandos» sueltos. Ahora se
  reconoce por el nombre del dispositivo HID (bus:vendor:producto.instancia) ✔.
- Al buscar, el Wiimote puede aparecer **sin nombre** (solo `B8-AE-6E-…`) hasta
  que BlueZ lo resuelve. `wiipad` lo reconoce también por el prefijo de la
  dirección, que es de Nintendo según la base de datos OUI de `hwdata` ✔.
- El Wii Remote Plus (`RVL-CNT-01-TR`, producto `0x0330`) se presenta con su
  Motion Plus integrado como un dispositivo «Motion Plus» más ✔.
- `EVIOCSFF` (subir un efecto de vibración) **bloquea** hasta que el dueño del
  dispositivo uinput responde. Por eso el simulador de pruebas atiende la
  vibración en un hilo propio.
- Un dispositivo virtual de teclado o ratón llega al escritorio de verdad. En
  las pruebas, la salida de teclado y ratón se vuelca a un fichero
  (`WIIPAD_PRUEBA_KBM`) para no hacer clics en la ventana que tengas abierta.

## 7. Apuntar sin barra de sensores: giroscopio por DSU

La cámara IR necesita dos luces infrarrojas; sin barra no hay puntero. La
alternativa es la de los mandos de Switch o PlayStation en Dolphin: el modo
«Point» por IMU, que integra el giroscopio. El Wii Remote Plus lleva el Motion
Plus dentro, y el kernel lo expone como «Nintendo Wii Remote Motion Plus»: lo
activa al abrir ese nodo, también con el Nunchuk puesto (modo «passthrough») ✔.

Conversiones, sacadas del código de Dolphin 2503 y del kernel ✔:

| Pieza | Qué hace |
|---|---|
| Kernel (`wiimod_mp_in_mp`) | `ABS_RX/RY/RZ` = yaw, roll, pitch (bytes 1, 2, 3 del informe), 8192·9/440 ≈ 167,6 cuentas por °/s, con el modo lento y el rápido ya unificados |
| Dolphin, cliente DSU | acelerómetro → `g·(ax, −az, −ay)` m/s²; giroscopio → `−(pitch, roll, yaw)` rad/s; cada semieje se recorta a ≥ 0 |
| Dolphin, Motion Plus emulado | bruto = cero + k·ω, con ω = (pitch, roll, yaw) en el mismo orden de bytes |
| wiipad → DSU | `ax = X/104`, `ay = −Z/104`, `az = −Y/104`; y la ω de Dolphin = **−(RZ, RY, RX)/k** (ver abajo) |

Con 104 cuentas por g, Dolphin reproduce **los mismos valores brutos** del
acelerómetro que mide el mando.

**El signo del giro no se puede sacar solo del código.** La primera versión pasaba
el Motion Plus tal cual («lo fiel al hardware»), y en el juego el puntero iba al
revés en horizontal y raro en vertical. La ω interna de Dolphin va **al revés que
los datos brutos en los tres ejes**. Eso se averiguó con la física:

- La gravedad que mide el mando gira con él: `da/dt = a × ω`. Es el mismo convenio
  que usa el filtro complementario de Dolphin, comprobado eje por eje con una réplica
  de su código ✔.
- `wiipad/autosigno.py` ajusta por mínimos cuadrados `da/dt ≈ Σ sᵢ·Tᵢ` con lo que
  mide el mando mientras se juega. Cada sᵢ debe salir ≈ +1, y si sale ≈ −1 ese eje
  va al revés. Con física sintética recupera los signos con factores de ±1,01, en
  unos 3 s de movimiento ✔.
- Con el mando real de RRC, jugando, detectó el alabeo invertido a los 15 s ✔.
- **Pero también se equivocó:** en otra partida invirtió el cabeceo por error durante
  3 minutos. El mando gira alrededor de la muñeca o el codo, a unos 30 cm, así que el
  acelerómetro mide también la aceleración lineal de la mano. Esa aceleración es
  proporcional a la aceleración angular del mismo giro y va **en contra** del término
  de la gravedad, con un peso r·Ω²/g: 0,1 a 0,3 Hz pero 11 a 3 Hz. Las correcciones
  rápidas de puntería invertían el veredicto. Se reprodujo en simulación ✔.
- Arreglos: paso bajo de 2.º orden (τ = 0,6 s) igual en acelerómetro y giroscopio,
  solo cuentan los instantes con giro real (> 6 °/s), ventanas independientes de
  15 s, y hacen falta 3 seguidas que lo digan con claridad (4 para el giro
  horizontal o para un eje ya confirmado). En 45 minutos simulados con temblor fuerte,
  reposos y sacudidas no hay ninguna inversión errónea ✔.
- Y, sobre todo, **ya no corrige solo**: los signos base están comprobados y todos
  los Motion Plus siguen el mismo diseño. Ahora solo confirma o avisa (registro y
  app). `"giro_autocorregir": true` en calibracion.json vuelve a activar la
  corrección automática; los signos se cambian a mano con `giro_signos_v2`.
- Probé también filtrar «los dos lados de la ecuación» (exacto en teoría): al derivar
  un acelerómetro cuantizado y filtrar tanto, domina el ruido y los factores se
  disparan. Se descartó.

Lo que hubo que resolver ✔:

- **Fallo de Dolphin 2503 (NaN):** en `ComplementaryFilter` (Dynamics.cpp), si la
  gravedad medida es *exactamente* paralela a la que espera (mando plano y quieto,
  p. ej. (0, 0, 104) cuentas) y solo se gira en horizontal (la zona muerta pone a
  0 los otros ejes), normaliza un producto vectorial nulo → **NaN**. La orientación
  queda en NaN para siempre: el puntero desaparece y ni recentrando vuelve. Se
  reprodujo con una réplica en Python de `EmulateIMUCursor` + `GetCameraPoints`.
  wiipad suma 0,00005 g a cada eje: imperceptible (una cuenta son 0,0096 g y
  Dolphin redondea), pero lo evita.
- **Sesgo del giroscopio:** el cero real de este Motion Plus está en
  (+2,0, +2,7, −0,5) °/s y el kernel resta el nominal (8192). wiipad lo mide con el
  mando en reposo: acelerómetro estable (≤ 3 cuentas) y ninguna muestra a más de
  1 °/s de la media. Basarse solo en la desviación típica no basta: al empezar a
  girar, las primeras muestras se colaban en el sesgo. Queda un residuo de ±0,1 °/s,
  muy por debajo de la zona muerta de Dolphin (1 °/s).
- **Ruido:** cabeceo y giro tienen σ ≈ 0,1 °/s. El alabeo de esta unidad tiene
  **saltos sueltos de hasta ±10 °/s** con el mando quieto (σ ≈ 1,7). Con el signo del
  alabeo mal y esos saltos, Dolphin creía que el mando estaba girado sobre su eje, y
  el movimiento horizontal se colaba en el vertical. Con una mediana de 5 muestras
  más un paso bajo, el alabeo baja a σ ≈ 0,5. Cabeceo y giro llevan solo un paso
  bajo de ~10 ms, y responden al 97 % en 50 ms.
- **Pruebas sin molestar:** el servicio de pruebas usa otro puerto DSU, otro socket
  y otros nombres de dispositivo, y el servicio de verdad ignora los mandos
  simulados. Antes, una prueba lanzada con Dolphin abierto le colaba a Dolphin el
  mando simulado.
- **La batería es lenta:** leer `power_supply/…/capacity` hace que hid-wiimote le
  pregunte al mando por Bluetooth (~80 ms). Leída en cada paquete, el servicio caía
  de 86 a 12 paquetes por segundo. Ahora se guarda 30 s.
- **Estado inicial:** evdev solo avisa de los cambios, así que al abrir un nodo
  hay que pedir los valores actuales con `EVIOCGABS`.

## Fuentes

- Código del driver: [torvalds/linux · drivers/hid/hid-wiimote-modules.c](https://github.com/torvalds/linux/blob/master/drivers/hid/hid-wiimote-modules.c) y `hid-wiimote-core.c`
- [WiiBrew · Wiimote](https://wiibrew.org/wiki/Wiimote): hardware, PIN, informes HID
- [Arch Wiki · XWiimote](https://wiki.archlinux.org/title/XWiimote) y [Arch Wiki · Wiimote](https://wiki.archlinux.org/title/Wiimote)
- [Página de manual de xwiimote(7)](https://manpages.debian.org/jessie/xwiimote/xwiimote.7.en.html)
- [Hilo de Universal Blue sobre ClassicBondedOnly y el error br-connection-create-socket](https://universal-blue.discourse.group/t/can-pair-and-use-one-wiimote-plus-rvl-cnt-01-but-not-another-wiimote-plus-connect-fails-failed-to-connect-org-bluez-error-failed-br-connection-create-socket/8242)
- [SDL · SDL_HINT_JOYSTICK_HIDAPI_WII](https://wiki.libsdl.org/SDL3/SDL_HINT_JOYSTICK_HIDAPI_WII/raw)
- [dkosmari/hid-wiimote-plus](https://github.com/dkosmari/hid-wiimote-plus)
- [mzimmerman/cwiid](https://github.com/mzimmerman/cwiid) · [WiiWill](https://beta.pkg.go.dev/github.com/Pippadi/WiiWill@v0.2.0)
- Dolphin 2503: [DualShockUDPClient](https://github.com/dolphin-emu/dolphin/tree/2503/Source/Core/InputCommon/ControllerInterface/DualShockUDPClient), [Dynamics.cpp](https://github.com/dolphin-emu/dolphin/blob/2503/Source/Core/Core/HW/WiimoteEmu/Dynamics.cpp), [MotionPlus.cpp](https://github.com/dolphin-emu/dolphin/blob/2503/Source/Core/Core/HW/WiimoteEmu/MotionPlus.cpp)
- [Mayflash DolphinBar](https://www.mayflash.com/product/W010.html) · [Batocera · DolphinBar](https://www.wiki.batocera.org/hardware:dolphinbar)
