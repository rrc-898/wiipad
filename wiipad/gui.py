"""Interfaz gráfica de wiipad (GTK 4 + libadwaita).

Habla con el servicio por su socket de control (control.py), así que se
puede abrir y cerrar mientras juegas: el servicio sigue funcionando.
"""

import math
import os
import subprocess
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import bluetooth  # noqa: E402
from .calibrar import PASOS, calcular  # noqa: E402
from .control import Cliente  # noqa: E402
from .perfiles import FICHERO_PERFILES  # noqa: E402

APP_ID = "io.github.rrc898.Wiipad"
BOTONES_WIIMOTE = ["ARRIBA", "ABAJO", "IZQUIERDA", "DERECHA", "A", "B", "1", "2", "MENOS", "HOME", "MAS"]
ETIQUETA = {"ARRIBA": "▲", "ABAJO": "▼", "IZQUIERDA": "◀", "DERECHA": "▶", "MAS": "+", "MENOS": "−", "HOME": "HOME"}
MODELOS = {"gen10": "Wii Remote", "gen20": "Wii Remote Plus", "balanceboard": "Balance Board",
           "procontroller": "Wii U Pro Controller"}
EXTENSIONES = {"none": "ninguna", "nunchuk": "Nunchuk", "classic": "Mando Clásico",
               "motionp": "Motion Plus", "motionp+nunchuk": "Motion Plus + Nunchuk",
               "motionp+classic": "Motion Plus + Mando Clásico", "unknown": "desconocida"}
COLOR_ABXY = {"A": (0.36, 0.72, 0.36), "B": (0.86, 0.33, 0.30), "X": (0.30, 0.55, 0.90), "Y": (0.95, 0.75, 0.25)}

CSS = """
.chip { padding: 6px 12px; border-radius: 999px; background: alpha(currentColor, .08); font-weight: bold; }
.chip.visto { background: color-mix(in srgb, var(--success-bg-color) 35%, transparent); color: var(--success-color); }
.chip.pulsado { background: var(--accent-bg-color); color: var(--accent-fg-color); }
.registro { font-family: monospace; padding: 10px; }
.tarjeta { padding: 12px; }
.dato { font-variant-numeric: tabular-nums; }
"""


# --------------------------------------------------------------------- dibujo
class Pincel:
    """Colores del tema actual para dibujar con cairo (claro u oscuro)."""

    def __init__(self, widget):
        c = widget.get_color()
        self.fg = (c.red, c.green, c.blue)
        a = Adw.StyleManager.get_default().get_accent_color_rgba()
        self.acento = (a.red, a.green, a.blue)

    def color(self, cr, rgb, alfa=1.0):
        cr.set_source_rgba(*rgb, alfa)

    def texto(self, cr, x, y, s, tam=12, rgb=None, alfa=1.0, negrita=False, centro=True):
        cr.select_font_face("Sans", 0, 1 if negrita else 0)
        cr.set_font_size(tam)
        ext = cr.text_extents(s)
        if centro:
            x -= ext.width / 2 + ext.x_bearing
            y -= ext.height / 2 + ext.y_bearing
        self.color(cr, rgb or self.fg, alfa)
        cr.move_to(x, y)
        cr.show_text(s)


def _redondeado(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _arco(cr, x, y, r, a0, a1):
    cr.new_sub_path()
    cr.arc(x, y, r, a0, a1)


def _boton(p, cr, forma, pulsado, etiqueta, tam=11):
    """forma: función que traza el contorno. Rellena con el acento si está pulsado."""
    cr.new_path()
    forma()
    p.color(cr, p.acento if pulsado else p.fg, 1.0 if pulsado else 0.10)
    cr.fill_preserve()
    p.color(cr, p.fg, 0.35)
    cr.set_line_width(1.2)
    cr.stroke()
    return (1, 1, 1) if pulsado else p.fg


def dibujar_wiimote(area, cr, w, h, e):
    p = Pincel(area)
    pul = set(e["botones"]) if e else set()
    bw, bh = 96, min(h - 20, 380)
    x0, y0 = (w - bw) / 2, (h - bh) / 2
    cx = w / 2
    if e and e.get("vibrando"):                       # ondas de vibración
        p.color(cr, p.acento, 0.6)
        cr.set_line_width(2)
        for lado in (-1, 1):
            for i in range(3):
                xx = cx + lado * (bw / 2 + 10 + i * 7)
                cr.move_to(xx, y0 + 120)
                cr.curve_to(xx + lado * 5, y0 + 150, xx - lado * 5, y0 + 180, xx, y0 + 210)
                cr.stroke()
    # B: el gatillo está detrás; se dibuja como una pestaña asomando a la derecha
    tb = "B" in pul
    col = _boton(p, cr, lambda: _redondeado(cr, x0 + bw - 6, y0 + 118, 26, 46, 8), tb, "B")
    p.texto(cr, x0 + bw + 10, y0 + 141, "B", 12, col, negrita=True)
    # cuerpo
    _redondeado(cr, x0, y0, bw, bh, 22)
    p.color(cr, p.fg, 0.06)
    cr.fill_preserve()
    p.color(cr, p.fg, 0.45)
    cr.set_line_width(2)
    cr.stroke()
    # ventana IR
    _redondeado(cr, x0 + 18, y0 + 8, bw - 36, 10, 4)
    p.color(cr, p.fg, 0.30)
    cr.fill()
    # cruceta
    yd, brazo, ancho = y0 + 78, 27, 17
    for nombre, (dx, dy) in {"ARRIBA": (0, -1), "ABAJO": (0, 1), "IZQUIERDA": (-1, 0), "DERECHA": (1, 0)}.items():
        bx = cx + dx * brazo / 1.6 - ancho / 2
        by = yd + dy * brazo / 1.6 - ancho / 2
        _boton(p, cr, lambda bx=bx, by=by: _redondeado(cr, bx, by, ancho, ancho, 3), nombre in pul, "")
    _redondeado(cr, cx - ancho / 2, yd - ancho / 2, ancho, ancho, 2)
    p.color(cr, p.fg, 0.10)
    cr.fill()
    # A
    col = _boton(p, cr, lambda: _arco(cr, cx, y0 + 145, 18, 0, 2 * math.pi), "A" in pul, "A")
    p.texto(cr, cx, y0 + 145, "A", 15, col, negrita=True)
    # − HOME +
    for nombre, dx, r in (("MENOS", -28, 9), ("HOME", 0, 10), ("MAS", 28, 9)):
        col = _boton(p, cr, lambda dx=dx, r=r: _arco(cr, cx + dx, y0 + 205, r, 0, 2 * math.pi), nombre in pul, "")
        if nombre == "HOME":                       # casita
            p.color(cr, col)
            cr.new_path()
            cr.move_to(cx - 5, y0 + 205)
            cr.line_to(cx, y0 + 200)
            cr.line_to(cx + 5, y0 + 205)
            cr.move_to(cx - 3.5, y0 + 204)
            cr.line_to(cx - 3.5, y0 + 209)
            cr.line_to(cx + 3.5, y0 + 209)
            cr.line_to(cx + 3.5, y0 + 204)
            cr.set_line_width(1.5)
            cr.stroke()
        else:
            p.texto(cr, cx + dx, y0 + 205, "−" if nombre == "MENOS" else "+", 13, col, negrita=True)
    # 1 y 2
    for nombre, yy in (("1", 268), ("2", 308)):
        col = _boton(p, cr, lambda yy=yy: _arco(cr, cx, y0 + yy, 14, 0, 2 * math.pi), nombre in pul, nombre)
        p.texto(cr, cx, y0 + yy, nombre, 13, col, negrita=True)
    # LEDs
    leds = e["leds"] if e else 0
    for i in range(4):
        lx = cx - 27 + i * 18
        _redondeado(cr, lx - 4, y0 + bh - 26, 8, 8, 2)
        p.color(cr, (0.35, 0.65, 1.0) if leds >> i & 1 else p.fg, 1.0 if leds >> i & 1 else 0.18)
        cr.fill()


def dibujar_acelerometro(area, cr, w, h, e):
    p = Pincel(area)
    if not e:
        return
    cab, alab = e["angulos"]
    # horizonte artificial
    r, cx, cy = 62, 76, h / 2
    cr.save()
    _arco(cr, cx, cy, r, 0, 2 * math.pi)
    cr.clip()
    p.color(cr, (0.35, 0.6, 0.95), 0.55)
    cr.paint()
    cr.translate(cx, cy)
    cr.rotate(math.radians(-alab))
    desplaz = max(-r, min(r, cab * r / 60))
    cr.rectangle(-2 * r, desplaz, 4 * r, 2 * r)
    p.color(cr, (0.55, 0.42, 0.28), 0.85)
    cr.fill()
    cr.restore()
    _arco(cr, cx, cy, r, 0, 2 * math.pi)
    p.color(cr, p.fg, 0.4)
    cr.set_line_width(2)
    cr.stroke()
    p.color(cr, p.fg, 0.9)
    cr.move_to(cx - 26, cy)
    cr.line_to(cx - 8, cy)
    cr.move_to(cx + 8, cy)
    cr.line_to(cx + 26, cy)
    cr.stroke()
    p.texto(cr, cx, cy + r + 14, f"punta {cab:+.0f}°  ·  giro {alab:+.0f}°", 10, alfa=0.75)
    # barras X Y Z
    x0, ancho = 160, w - 175
    for i, (eje, v) in enumerate(zip("XYZ", e["acel"])):
        y = 22 + i * 30
        p.texto(cr, x0, y + 6, eje, 12, negrita=True, centro=False)
        bx = x0 + 18
        _redondeado(cr, bx, y, ancho - 60, 12, 6)
        p.color(cr, p.fg, 0.10)
        cr.fill()
        mitad = bx + (ancho - 60) / 2
        largo = max(-1, min(1, v / 250)) * (ancho - 60) / 2
        cr.rectangle(min(mitad, mitad + largo), y, abs(largo), 12)
        p.color(cr, p.acento)
        cr.fill()
        p.texto(cr, bx + ancho - 52, y + 6, f"{v:+d}", 11, centro=False, alfa=0.8)
    agit = e.get("agitar")
    p.texto(cr, x0, 120, f"|a| = {e['g']:.2f} g", 12, centro=False)
    if e.get("giro"):
        gp, gr, gy = e["giro"]
        p.texto(cr, x0, 210, f"giroscopio (°/s): cabeceo {gp:+5.1f}  alabeo {gr:+5.1f}  giro {gy:+5.1f}",
                10, centro=False, alfa=0.75)
        ver = e.get("giro_verificado") or []
        p.texto(cr, x0, 226, "signos comprobados con la gravedad: " + (", ".join(ver) or "aún no (mueve el mando)"),
                10, centro=False, alfa=0.6)
    if agit:
        p.texto(cr, x0 + 110, 120, "¡AGITADO!", 12, p.acento, negrita=True, centro=False)
    # volante / inclinación tal y como los ve el perfil
    for i, (nombre, val) in enumerate((("volante", (e["ejes"].get("volante") or [0, 0])[0]),
                                       ("inclinación X", (e["ejes"].get("inclinacion") or [0, 0])[0]),
                                       ("inclinación Y", (e["ejes"].get("inclinacion") or [0, 0])[1]))):
        y = 140 + i * 22
        p.texto(cr, x0, y + 5, nombre, 10, centro=False, alfa=0.75)
        bx = x0 + 90
        bl = ancho - 100
        _redondeado(cr, bx, y, bl, 8, 4)
        p.color(cr, p.fg, 0.10)
        cr.fill()
        _arco(cr, bx + bl / 2 + val * bl / 2, y + 4, 6, 0, 2 * math.pi)
        p.color(cr, p.acento)
        cr.fill()


def dibujar_ir(area, cr, w, h, e):
    p = Pincel(area)
    # vista de la cámara (1024x768)
    cw = min(w - 20, (h - 30) * 4 / 3)
    ch = cw * 3 / 4
    x0, y0 = (w - cw) / 2, 6
    _redondeado(cr, x0, y0, cw, ch, 8)
    p.color(cr, (0.05, 0.05, 0.08), 0.9)
    cr.fill()
    if not e or e["ir"] is None:
        p.texto(cr, w / 2, y0 + ch / 2, "cámara apagada", 12, (1, 1, 1), 0.6)
        return
    if not e["ir"]:
        p.texto(cr, w / 2, y0 + ch / 2 - 8, "no veo ninguna luz infrarroja", 12, (1, 1, 1), 0.75)
        p.texto(cr, w / 2, y0 + ch / 2 + 12, "¿barra de sensores encendida?", 11, (1, 1, 1), 0.5)
    for x, y in e["ir"]:
        px, py = x0 + x / 1023 * cw, y0 + y / 767 * ch
        for rad, alfa in ((12, 0.25), (6, 0.6), (3, 1.0)):
            _arco(cr, px, py, rad, 0, 2 * math.pi)
            p.color(cr, (1.0, 0.85, 0.5), alfa)
            cr.fill()
    if e.get("ir_crudo"):
        mx, my = e["ir_crudo"]
        _arco(cr, x0 + mx / 1023 * cw, y0 + my / 767 * ch, 4, 0, 2 * math.pi)
        p.color(cr, p.acento)
        cr.fill()
    if e.get("ir_pos"):
        nx, ny = e["ir_pos"]
        p.texto(cr, w / 2, y0 + ch + 14, f"puntero en pantalla: {nx * 100:.0f} %, {ny * 100:.0f} %", 11, alfa=0.8)


def _stick(p, cr, cx, cy, r, x, y, etiqueta=""):
    _arco(cr, cx, cy, r, 0, 2 * math.pi)
    p.color(cr, p.fg, 0.08)
    cr.fill_preserve()
    p.color(cr, p.fg, 0.35)
    cr.set_line_width(1.5)
    cr.stroke()
    _arco(cr, cx + x * r * 0.8, cy - y * r * 0.8, r * 0.38, 0, 2 * math.pi)
    p.color(cr, p.acento if abs(x) > 0.05 or abs(y) > 0.05 else p.fg, 0.9 if abs(x) > 0.05 or abs(y) > 0.05 else 0.35)
    cr.fill()
    if etiqueta:
        p.texto(cr, cx, cy + r + 12, etiqueta, 10, alfa=0.7)


def dibujar_extension(area, cr, w, h, e):
    p = Pincel(area)
    if not e:
        return
    if e.get("nunchuk"):
        n = e["nunchuk"]
        m = max(n["max"], 1)
        _stick(p, cr, 80, h / 2, 46, n["stick"][0] / m, n["stick"][1] / m, "stick")
        for nombre, yy, ancho in (("C", h / 2 - 30, 34), ("Z", h / 2 + 18, 46)):
            col = _boton(p, cr, lambda yy=yy, ancho=ancho: _redondeado(cr, 170, yy, ancho, 26, 8), nombre in e["botones"], nombre)
            p.texto(cr, 170 + ancho / 2, yy + 13, nombre, 13, col, negrita=True)
        ax, ay, az = n["acel"]
        p.texto(cr, 240, h / 2, f"acel {ax:+d} {ay:+d} {az:+d}", 10, centro=False, alfa=0.7)
    elif e.get("clasico"):
        c = e["clasico"]
        m = max(c["max"], 1)
        _stick(p, cr, 70, h / 2, 36, c["izq"][0] / m, c["izq"][1] / m, "izq")
        _stick(p, cr, w - 70, h / 2, 36, c["der"][0] / m, c["der"][1] / m, "der")
        pulsados = [b[3:] for b in e["botones"] if b.startswith("CC_")]
        p.texto(cr, w / 2, h / 2, " ".join(pulsados) or "Mando Clásico", 12, alfa=0.85)
    else:
        p.texto(cr, w / 2, h / 2 - 10, "Sin Nunchuk ni Mando Clásico", 13, alfa=0.7)
        p.texto(cr, w / 2, h / 2 + 12, "enchúfalo y aparecerá aquí al momento", 11, alfa=0.5)


def dibujar_salida(area, cr, w, h, e):
    p = Pincel(area)
    s = (e or {}).get("salida")
    if not s:
        p.texto(cr, w / 2, h / 2, "sin datos del mando virtual", 12, alfa=0.6)
        return
    pb = set(s["botones"])
    # gatillos y botones superiores
    for i, (nom, val, x) in enumerate((("LT", s["lt"], 30), ("RT", s["rt"], w - 110))):
        _redondeado(cr, x, 8, 80, 12, 6)
        p.color(cr, p.fg, 0.10)
        cr.fill()
        _redondeado(cr, x, 8, 80 * val / 255, 12, 6)
        p.color(cr, p.acento)
        cr.fill()
        p.texto(cr, x + 40, 29, nom, 10, alfa=0.7)
    for nom, x in (("LB", 30), ("RB", w - 110)):
        col = _boton(p, cr, lambda x=x: _redondeado(cr, x, 38, 80, 18, 9), nom in pb, nom)
        p.texto(cr, x + 40, 47, nom, 11, col, negrita=True)
    # sticks
    _stick(p, cr, 70, 105, 30, s["lx"] / 32767, -s["ly"] / 32767, "stick izq")
    _stick(p, cr, w - 130, 160, 30, s["rx"] / 32767, -s["ry"] / 32767, "stick der")
    # cruceta
    cx, cy = 130, 165
    for nombre, (dx, dy), activo in (("u", (0, -1), s["hy"] < 0), ("d", (0, 1), s["hy"] > 0),
                                     ("l", (-1, 0), s["hx"] < 0), ("r", (1, 0), s["hx"] > 0)):
        _boton(p, cr, lambda dx=dx, dy=dy: _redondeado(cr, cx + dx * 15 - 8, cy + dy * 15 - 8, 16, 16, 3), activo, "")
    # ABXY
    bx, by = w - 70, 100
    for nombre, (dx, dy) in {"A": (0, 1), "B": (1, 0), "X": (-1, 0), "Y": (0, -1)}.items():
        x, y = bx + dx * 22, by + dy * 22
        _arco(cr, x, y, 13, 0, 2 * math.pi)
        p.color(cr, COLOR_ABXY[nombre], 1.0 if nombre in pb else 0.22)
        cr.fill()
        p.texto(cr, x, y, nombre, 12, (1, 1, 1) if nombre in pb else COLOR_ABXY[nombre], negrita=True)
    # Back Guide Start
    for nombre, dx, etiqueta in (("BACK", -36, "Back"), ("GUIDE", 0, "Guide"), ("START", 36, "Start")):
        _boton(p, cr, lambda dx=dx: _arco(cr, w / 2 + dx, 100, 10 if nombre != "GUIDE" else 13, 0, 2 * math.pi),
               nombre in pb, "")
        p.texto(cr, w / 2 + dx, 122, etiqueta, 9, alfa=0.65)


# ------------------------------------------------------------------ ventana
class Ventana(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Wiipad")
        self.set_default_size(1060, 800)
        self.cliente = Cliente()
        self.estado = None            # última respuesta de «estado»
        self.info_perfiles = None     # última respuesta de «perfiles»
        self.jugador = 1
        self.anterior = set()         # botones del instante anterior (para detectar pulsaciones)
        self.vistos = set()
        self.acel_min, self.acel_max = [999] * 3, [-999] * 3
        self.cal_pasos, self.cal_i, self.cal_capturas = [], -1, {}
        self.buscando = False
        self.cancelar_busqueda = False
        self._actualizando = False

        self.toasts = Adw.ToastOverlay()
        self.pila = Adw.ViewStack()
        self.toasts.set_child(self.pila)
        cabecera = Adw.HeaderBar()
        cabecera.set_title_widget(Adw.ViewSwitcher(stack=self.pila, policy=Adw.ViewSwitcherPolicy.WIDE))
        caja = Gtk.Box(spacing=8)
        caja.append(Gtk.Label(label="Servicio"))
        self.interruptor = Gtk.Switch(valign=Gtk.Align.CENTER,
                                      tooltip_text="El servicio traduce el Wiimote a mando de Xbox. "
                                                   "Si lo apagas, los juegos dejan de recibirlo.")
        self.interruptor.connect("notify::active", self._al_cambiar_servicio)
        caja.append(self.interruptor)
        cabecera.pack_end(caja)
        vista = Adw.ToolbarView()
        vista.add_top_bar(cabecera)
        vista.set_content(self.toasts)
        barra = Adw.ViewSwitcherBar(stack=self.pila)
        vista.add_bottom_bar(barra)
        self.set_content(vista)

        self.pila.add_titled_with_icon(self._pagina_mando(), "mando", "Mando", "input-gaming-symbolic")
        self.pila.add_titled_with_icon(self._pagina_conectar(), "conectar", "Conectar", "bluetooth-symbolic")
        self.pila.add_titled_with_icon(self._pagina_perfiles(), "perfiles", "Perfiles", "view-list-symbolic")
        self.pila.add_titled_with_icon(self._pagina_pruebas(), "pruebas", "Pruebas", "emblem-ok-symbolic")
        self.pila.connect("notify::visible-child-name", lambda *_: self._refrescar_bt())

        pagina = os.environ.get("WIIPAD_GUI_PAGINA")   # para capturas: abrir en otra pestaña
        if pagina:
            self.pila.set_visible_child_name(pagina)
        GLib.timeout_add(40, self._tic)
        GLib.timeout_add_seconds(4, self._tic_lento)
        self._refrescar_bt()

    def avisar(self, texto):
        self.toasts.add_toast(Adw.Toast(title=texto, timeout=3))

    def pedir(self, orden, **datos):
        r = self.cliente.pedir(orden, **datos)
        if r is None:
            self.avisar("El servicio no responde")
        elif not r.get("ok"):
            self.avisar(r.get("error", "error"))
        return r

    # --------------------------------------------------------------- Mando
    def _pagina_mando(self):
        self.pila_mando = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        sin_servicio = Adw.StatusPage(icon_name="system-shutdown-symbolic", title="El servicio está parado",
                                      description="Sin él, el Wiimote no llega a los juegos.")
        b = Gtk.Button(label="Iniciar servicio", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        b.connect("clicked", lambda *_: self._servicio(True))
        sin_servicio.set_child(b)
        self.pila_mando.add_named(sin_servicio, "sin_servicio")
        sin_mando = Adw.StatusPage(icon_name="input-gaming-symbolic", title="Ningún Wiimote conectado",
                                   description="Si ya está emparejado, pulsa cualquier botón del mando.\n"
                                               "Si es la primera vez, emparéjalo en «Conectar».")
        b = Gtk.Button(label="Conectar un mando", halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        b.connect("clicked", lambda *_: self.pila.set_visible_child_name("conectar"))
        sin_mando.set_child(b)
        self.pila_mando.add_named(sin_mando, "sin_mando")

        caja = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                       margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        # fila de datos
        fila = Gtk.Box(spacing=18)
        self.sel_jugador = Gtk.DropDown.new_from_strings(["Jugador 1"])
        self.sel_jugador.connect("notify::selected", self._al_elegir_jugador)
        fila.append(self.sel_jugador)
        self.lbl_modelo = Gtk.Label(css_classes=["title-3"])
        fila.append(self.lbl_modelo)
        self.lbl_mac = Gtk.Label(css_classes=["dim-label", "dato"])
        fila.append(self.lbl_mac)
        bat = Gtk.Box(spacing=6)
        bat.append(Gtk.Image(icon_name="battery-symbolic"))
        self.nivel_bat = Gtk.LevelBar(min_value=0, max_value=100, valign=Gtk.Align.CENTER, width_request=80)
        bat.append(self.nivel_bat)
        self.lbl_bat = Gtk.Label(css_classes=["dato"])
        bat.append(self.lbl_bat)
        fila.append(bat)
        self.lbl_ext = Gtk.Label(css_classes=["dim-label"])
        fila.append(self.lbl_ext)
        fila.append(Gtk.Box(hexpand=True))
        fila.append(Gtk.Label(label="Perfil"))
        self.sel_perfil = Gtk.DropDown.new_from_strings(["—"])
        self.sel_perfil.connect("notify::selected", self._al_elegir_perfil)
        fila.append(self.sel_perfil)
        caja.append(fila)

        rejilla = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3,
                              min_children_per_line=1, row_spacing=12, column_spacing=12, homogeneous=False)
        self.lienzos = []

        def tarjeta(titulo, dibujo, ancho, alto, subtitulo=None):
            t = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["card", "tarjeta"])
            t.append(Gtk.Label(label=titulo, xalign=0, css_classes=["heading"]))
            lienzo = Gtk.DrawingArea(content_width=ancho, content_height=alto, hexpand=True)
            lienzo.set_draw_func(lambda a, cr, w, h: dibujo(a, cr, w, h, self.mando_actual()))
            self.lienzos.append(lienzo)
            t.append(lienzo)
            if subtitulo:
                t.append(subtitulo)
            rejilla.append(t)

        tarjeta("Wiimote", dibujar_wiimote, 200, 400)
        tarjeta("Acelerómetro e inclinación", dibujar_acelerometro, 400, 210)
        tarjeta("Cámara infrarroja", dibujar_ir, 300, 250)
        tarjeta("Extensión", dibujar_extension, 330, 140)
        self.lbl_teclas = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"])
        tarjeta("Lo que recibe el juego (mando de Xbox virtual)", dibujar_salida, 360, 210, self.lbl_teclas)
        desliz = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        caja.append(rejilla)
        desliz.set_child(caja)
        self.pila_mando.add_named(desliz, "panel")
        return self.pila_mando

    def mando_actual(self):
        if not self.estado:
            return None
        ms = self.estado["mandos"]
        return ms[self.jugador - 1] if 0 < self.jugador <= len(ms) else None

    def _al_elegir_jugador(self, dd, _):
        if not self._actualizando:
            self.jugador = dd.get_selected() + 1

    def _al_elegir_perfil(self, dd, _):
        if not self._actualizando and self.mando_actual():
            if dd.get_selected() != self.mando_actual()["perfil"]:
                self.pedir("perfil", jugador=self.jugador, indice=dd.get_selected())

    # ------------------------------------------------------------ Conectar
    def _pagina_conectar(self):
        pag = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Bluetooth")
        self.fila_adaptador = Adw.ActionRow(title="Adaptador", subtitle="comprobando…")
        self.fila_adaptador.add_prefix(Gtk.Image(icon_name="bluetooth-symbolic"))
        g.add(self.fila_adaptador)
        pag.add(g)

        g = Adw.PreferencesGroup(title="Emparejar un mando",
                                 description="Solo hace falta la primera vez. Después, pulsa cualquier "
                                             "botón del Wiimote y se reconecta solo.")
        for n, texto in enumerate(("Pulsa «Buscar y emparejar».",
                                   "Abre la tapa de las pilas del Wiimote.",
                                   "Pulsa UNA vez el botón rojo SYNC: los 4 LEDs azules parpadean.",
                                   "Espera: al conectarse vibra y se queda encendido el LED del jugador."), 1):
            fila = Adw.ActionRow(title=texto)
            fila.add_prefix(Gtk.Label(label=str(n), css_classes=["title-4", "accent"], width_chars=2))
            g.add(fila)
        botones = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=12)
        self.btn_buscar = Gtk.Button(label="Buscar y emparejar", css_classes=["pill", "suggested-action"])
        self.btn_buscar.connect("clicked", self._buscar)
        botones.append(self.btn_buscar)
        self.giro = Adw.Spinner(visible=False)
        botones.append(self.giro)
        self.btn_cancelar = Gtk.Button(label="Cancelar", css_classes=["pill"], visible=False)
        self.btn_cancelar.connect("clicked", lambda *_: setattr(self, "cancelar_busqueda", True))
        botones.append(self.btn_cancelar)
        g.add(botones)
        self.registro = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                     css_classes=["registro"], top_margin=8, bottom_margin=8)
        self.marco_registro = Gtk.ScrolledWindow(min_content_height=130, margin_top=12, css_classes=["card"],
                                                 visible=False)
        self.marco_registro.set_child(self.registro)
        g.add(self.marco_registro)
        pag.add(g)

        self.grupo_conocidos = Adw.PreferencesGroup(title="Mandos emparejados")
        refrescar = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat"], tooltip_text="Actualizar")
        refrescar.connect("clicked", lambda *_: self._refrescar_bt(forzar=True))
        self.grupo_conocidos.set_header_suffix(refrescar)
        self.filas_conocidos = []
        pag.add(self.grupo_conocidos)

        g = Adw.PreferencesGroup(title="¿No se conecta?")
        for t, s in (("Usa el botón rojo SYNC, no 1+2",
                      "Con 1+2 el mando no se vincula y Linux lo rechaza (ClassicBondedOnly de BlueZ)."),
                     ("El modo visible dura unos 20 s", "Si los LEDs dejan de parpadear, vuelve a pulsar SYNC."),
                     ("Olvídalo y empareja de nuevo", "Si estaba emparejado con otra consola u ordenador.")):
            g.add(Adw.ActionRow(title=t, subtitle=s))
        pag.add(g)
        return pag

    def _escribir(self, texto):
        buf = self.registro.get_buffer()
        buf.insert(buf.get_end_iter(), texto + "\n")
        self.registro.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 0)

    def _buscar(self, *_):
        if self.buscando:
            return
        self.buscando, self.cancelar_busqueda = True, False
        self.btn_buscar.set_sensitive(False)
        self.giro.set_visible(True)
        self.btn_cancelar.set_visible(True)
        self.registro.get_buffer().set_text("")
        self.marco_registro.set_visible(True)
        log = lambda t: GLib.idle_add(self._escribir, t)

        def trabajo():
            mac = bluetooth.conectar(log=log, cancelado=lambda: self.cancelar_busqueda)
            GLib.idle_add(fin, mac)

        def fin(mac):
            self.buscando = False
            self.btn_buscar.set_sensitive(True)
            self.giro.set_visible(False)
            self.btn_cancelar.set_visible(False)
            if mac:
                self.avisar("Wiimote conectado")
                self.pila.set_visible_child_name("mando")
            self._refrescar_bt(forzar=True)

        threading.Thread(target=trabajo, daemon=True).start()

    def _refrescar_bt(self, forzar=False):
        if not forzar and self.pila.get_visible_child_name() != "conectar":
            return

        def trabajo():
            datos = (bluetooth.estado_adaptador(), bluetooth.listar())
            GLib.idle_add(self._pintar_bt, *datos)

        threading.Thread(target=trabajo, daemon=True).start()

    def _pintar_bt(self, adaptador, conocidos):
        hay, encendido, servicio = adaptador
        self.fila_adaptador.set_subtitle(
            "encendido y listo" if encendido else "apagado" if hay else
            "el servicio bluetooth no está activo" if not servicio else "no se encuentra ningún adaptador")
        for f in self.filas_conocidos:
            self.grupo_conocidos.remove(f)
        self.filas_conocidos = []
        if not conocidos:
            f = Adw.ActionRow(title="Ninguno todavía", subtitle="Empareja uno arriba")
            self.grupo_conocidos.add(f)
            self.filas_conocidos.append(f)
        for w in conocidos:
            estado = "conectado" if w["conectado"] else "desconectado (pulsa un botón del mando)"
            f = Adw.ActionRow(title=w["nombre"], subtitle=f"{w['mac']} · {estado}"
                              + ("" if w["vinculado"] else " · sin vincular"))
            f.add_prefix(Gtk.Image(icon_name="input-gaming-symbolic"))
            if w["conectado"]:
                b = Gtk.Button(label="Desconectar", valign=Gtk.Align.CENTER)
                b.connect("clicked", lambda _b, mac=w["mac"]: self._en_hilo(bluetooth.desconectar, mac, "Desconectado"))
                f.add_suffix(b)
            b = Gtk.Button(label="Olvidar", valign=Gtk.Align.CENTER, css_classes=["destructive-action"])
            b.connect("clicked", lambda _b, w=w: self._confirmar_olvidar(w))
            f.add_suffix(b)
            self.grupo_conocidos.add(f)
            self.filas_conocidos.append(f)
        return False

    def _en_hilo(self, funcion, mac, mensaje):
        def trabajo():
            ok = funcion(mac)
            GLib.idle_add(lambda: (self.avisar(mensaje if ok else "No se pudo"), self._refrescar_bt(True)))
        threading.Thread(target=trabajo, daemon=True).start()

    def _confirmar_olvidar(self, w):
        d = Adw.AlertDialog(heading=f"¿Olvidar {w['nombre']}?",
                            body="Se borra el emparejamiento. Para volver a usarlo tendrás que "
                                 "emparejarlo otra vez con el botón SYNC.")
        d.add_response("cancelar", "Cancelar")
        d.add_response("olvidar", "Olvidar")
        d.set_response_appearance("olvidar", Adw.ResponseAppearance.DESTRUCTIVE)
        d.connect("response", lambda _d, r: r == "olvidar" and self._en_hilo(bluetooth.olvidar, w["mac"], "Mando olvidado"))
        d.present(self)

    # ------------------------------------------------------------ Perfiles
    def _pagina_perfiles(self):
        pag = Adw.PreferencesPage()
        self.grupo_perfiles = Adw.PreferencesGroup(
            title="Perfil activo",
            description="Desde el mando: HOME + (+) siguiente · HOME + (−) anterior. "
                        "Los LEDs muestran el número de perfil al cambiar.")
        self.filas_perfiles = []
        self.radios_perfiles = []
        pag.add(self.grupo_perfiles)
        g = Adw.PreferencesGroup(title="Opciones")
        self.fila_vibracion = Adw.SwitchRow(title="Vibración de los juegos",
                                            subtitle="También con HOME + 2 desde el mando")
        self.fila_vibracion.connect("notify::active", self._al_cambiar_vibracion)
        g.add(self.fila_vibracion)
        fila = Adw.ActionRow(title="Editar los perfiles", subtitle=FICHERO_PERFILES)
        b = Gtk.Button(label="Abrir", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: Gio.AppInfo.launch_default_for_uri(
            GLib.filename_to_uri(FICHERO_PERFILES, None), None))
        fila.add_suffix(b)
        b = Gtk.Button(label="Recargar", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        b.connect("clicked", self._recargar)
        fila.add_suffix(b)
        g.add(fila)
        pag.add(g)
        return pag

    def _construir_perfiles(self):
        for f in self.filas_perfiles:
            self.grupo_perfiles.remove(f)
        self.filas_perfiles, self.radios_perfiles = [], []
        grupo_radio = None
        for i, p in enumerate(self.info_perfiles["perfiles"]):
            f = Adw.ExpanderRow(title=p["nombre"], subtitle=p["descripcion"])
            r = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if grupo_radio:
                r.set_group(grupo_radio)
            grupo_radio = grupo_radio or r
            r.connect("toggled", lambda rb, i=i: rb.get_active() and not self._actualizando
                      and self.pedir("perfil", jugador=self.jugador, indice=i))
            f.add_prefix(r)
            for fuente, destinos in p["botones"].items():
                sub = Adw.ActionRow(title=ETIQUETA.get(fuente, fuente))
                sub.add_suffix(Gtk.Label(label="  +  ".join(destinos), css_classes=["dim-label", "dato"]))
                f.add_row(sub)
            for fuente, destino in p["ejes"].items():
                sub = Adw.ActionRow(title=f"{fuente} (eje)")
                sub.add_suffix(Gtk.Label(label=destino, css_classes=["dim-label", "dato"]))
                f.add_row(sub)
            self.grupo_perfiles.add(f)
            self.filas_perfiles.append(f)
            self.radios_perfiles.append(r)
        nombres = [p["nombre"] for p in self.info_perfiles["perfiles"]]
        self._actualizando = True
        self.sel_perfil.set_model(Gtk.StringList.new(nombres))
        self._actualizando = False

    def _recargar(self, *_):
        r = self.pedir("recargar")
        if r and r.get("ok"):
            self.info_perfiles = self.cliente.pedir("perfiles")
            self._construir_perfiles()
            self.avisar("Perfiles recargados")

    def _al_cambiar_vibracion(self, fila, _):
        if not self._actualizando and self.mando_actual():
            self.pedir("vibracion", jugador=self.jugador, activa=fila.get_active())

    # ------------------------------------------------------------- Pruebas
    def _pagina_pruebas(self):
        pag = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(title="Comprobar el mando",
                                 description="Pulsa cada botón y mueve el mando: se marca en verde al detectarlo.")
        reiniciar = Gtk.Button(icon_name="view-refresh-symbolic", css_classes=["flat"], tooltip_text="Empezar de nuevo")
        reiniciar.connect("clicked", self._reiniciar_comprobacion)
        g.set_header_suffix(reiniciar)
        flujo = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=11,
                            row_spacing=8, column_spacing=8)
        self.chips = {}
        for b in BOTONES_WIIMOTE:
            chip = Gtk.Label(label=ETIQUETA.get(b, b), css_classes=["chip"])
            self.chips[b] = chip
            flujo.append(chip)
        g.add(flujo)
        pag.add(g)
        g = Adw.PreferencesGroup()
        self.filas_sensores = {}
        for clave, titulo, sub in (
                ("acel", "Acelerómetro", "Inclina el mando hacia varios lados"),
                ("agitar", "Gesto de agitar", "Sacude el mando con fuerza"),
                ("ir", "Cámara infrarroja", "Apunta a la barra de sensores (tiene que estar encendida)"),
                ("nunchuk", "Nunchuk", "Enchúfalo, mueve el stick y pulsa C y Z (opcional)")):
            f = Adw.ActionRow(title=titulo, subtitle=sub)
            icono = Gtk.Image(icon_name="radio-symbolic")
            f.add_suffix(icono)
            self.filas_sensores[clave] = icono
            g.add(f)
        pag.add(g)

        g = Adw.PreferencesGroup(title="Vibración y LEDs")
        f = Adw.ActionRow(title="Vibración", subtitle="El motor del Wiimote debería zumbar medio segundo")
        b = Gtk.Button(label="Vibrar", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self.pedir("vibrar", jugador=self.jugador, segundos=0.5))
        f.add_suffix(b)
        g.add(f)
        f = Adw.ActionRow(title="LEDs", subtitle="Se encienden uno a uno y luego vuelven al número de jugador")
        b = Gtk.Button(label="Probar", valign=Gtk.Align.CENTER)
        b.connect("clicked", self._probar_leds)
        f.add_suffix(b)
        g.add(f)
        pag.add(g)

        g = Adw.PreferencesGroup(title="Calibración",
                                 description="Mide hacia dónde crece cada eje en TU mando, para que el volante, "
                                             "la inclinación y el puntero no vayan al revés. En cada paso pon el "
                                             "mando como se indica y pulsa A en el Wiimote (B para saltar el paso).")
        self.fila_cal = Adw.ActionRow(title="Listo para empezar", subtitle="Unos 30 segundos")
        self.fila_cal.add_prefix(Gtk.Image(icon_name="find-location-symbolic"))
        self.btn_cal = Gtk.Button(label="Empezar", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        self.btn_cal.connect("clicked", self._cal_boton)
        self.btn_cal_saltar = Gtk.Button(label="Saltar", valign=Gtk.Align.CENTER, visible=False)
        self.btn_cal_saltar.connect("clicked", lambda *_: self._cal_avanzar(None))
        self.fila_cal.add_suffix(self.btn_cal_saltar)
        self.fila_cal.add_suffix(self.btn_cal)
        g.add(self.fila_cal)
        self.lbl_cal = Gtk.Label(xalign=0, wrap=True, css_classes=["dim-label"], margin_top=8)
        g.add(self.lbl_cal)
        f = Adw.ActionRow(title="Centrar ahora", subtitle="La postura actual pasa a ser el centro (como HOME + 1)")
        b = Gtk.Button(label="Centrar", valign=Gtk.Align.CENTER)
        b.connect("clicked", lambda *_: self.pedir("centrar", jugador=self.jugador) and self.avisar("Centrado"))
        f.add_suffix(b)
        g.add(f)
        pag.add(g)
        return pag

    def _reiniciar_comprobacion(self, *_):
        self.vistos = set()
        self.acel_min, self.acel_max = [999] * 3, [-999] * 3

    def _probar_leds(self, *_):
        for i, mascara in enumerate((1, 2, 4, 8, 15, 0)):
            GLib.timeout_add(i * 350, lambda m=mascara: self.pedir("leds", jugador=self.jugador,
                                                                   mascara=m, segundos=0.6) and False)

    def _cal_boton(self, *_):
        if self.cal_i < 0:                 # empezar
            e = self.mando_actual()
            if not e:
                self.avisar("Conecta primero el Wiimote")
                return
            self.cal_pasos = [p for p in PASOS if p[3] != "ir" or "ir" in e["partes"]]
            self.cal_i, self.cal_capturas = 0, {}
            self.btn_cal.set_label("Capturar")
            self.btn_cal_saltar.set_visible(True)
            self.lbl_cal.set_label("")
            self._cal_mostrar()
        else:
            self._cal_capturar()

    def _cal_mostrar(self):
        clave, sec, texto, _ = self.cal_pasos[self.cal_i]
        self.fila_cal.set_title(f"Paso {self.cal_i + 1} de {len(self.cal_pasos)} · {sec}")
        self.fila_cal.set_subtitle(f"{texto}, y pulsa A en el Wiimote")

    def _cal_capturar(self):
        e = self.mando_actual()
        if not e:
            return
        clave, _, _, tipo = self.cal_pasos[self.cal_i]
        if tipo == "ir":
            if not e.get("ir_crudo"):
                self.avisar("La cámara no ve la barra de sensores")
                return
            valor = e["ir_crudo"]
        else:
            valor = e["angulos"]
        self.pedir("vibrar", jugador=self.jugador, segundos=0.08)
        self._cal_avanzar(valor)

    def _cal_avanzar(self, valor):
        clave = self.cal_pasos[self.cal_i][0]
        if valor is not None:
            self.cal_capturas[clave] = valor
        else:   # saltar: se saltan también los pasos que dependen de este
            dependientes = {"volante_0": {"volante_1"}, "vertical_0": {"vertical_arriba", "vertical_derecha"},
                            "ir_1": {"ir_2"}}.get(clave, set())
            self.cal_pasos = [p for p in self.cal_pasos if p[0] not in dependientes]
        self.cal_i += 1
        if self.cal_i < len(self.cal_pasos):
            self._cal_mostrar()
            return
        info = self.cliente.pedir("perfiles")
        cal = dict(info["calibracion"]) if info else {}
        mensajes = calcular(self.cal_capturas, cal)
        if mensajes:
            self.pedir("calibracion", valores=cal)
        self.lbl_cal.set_label("\n".join(mensajes) or "No se capturó nada.")
        self.fila_cal.set_title("Calibración terminada" if mensajes else "Calibración cancelada")
        self.fila_cal.set_subtitle("Guardada" if mensajes else "No se ha cambiado nada")
        self.cal_i = -1
        self.btn_cal.set_label("Empezar otra vez")
        self.btn_cal_saltar.set_visible(False)

    # -------------------------------------------------------- servicio / tic
    def _servicio(self, encender):
        def trabajo():
            subprocess.run(["systemctl", "--user", "start" if encender else "stop", "wiipad"])
        threading.Thread(target=trabajo, daemon=True).start()

    def _al_cambiar_servicio(self, sw, _):
        if not self._actualizando:
            self._servicio(sw.get_active())

    def _tic_lento(self):
        self._refrescar_bt()
        return True

    def _tic(self):
        # Solo se encienden sensores para dibujarlos (acelerómetro, IR) si la ventana
        # tiene el foco y se está mirando el mando. Con la app abierta en segundo plano
        # mientras juegas, el Wiimote sigue sin mandar datos de movimiento que no hacen falta.
        mirando = self.is_active() and self.pila.get_visible_child_name() in ("mando", "pruebas")
        r = self.cliente.pedir("estado", observar=mirando)
        self.estado = r if r and r.get("ok") else None
        self._actualizando = True
        try:
            self.interruptor.set_active(self.estado is not None)
            if self.estado is None:
                self.info_perfiles = None
                self.pila_mando.set_visible_child_name("sin_servicio")
                return True
            if self.info_perfiles is None:
                self.info_perfiles = self.cliente.pedir("perfiles")
                if self.info_perfiles:
                    self._construir_perfiles()
            conectados = [m for m in self.estado["mandos"] if m["conectado"]]
            if not conectados:
                self.pila_mando.set_visible_child_name("sin_mando")
                return True
            if not self.mando_actual() or not self.mando_actual()["conectado"]:
                self.jugador = conectados[0]["jugador"]
            self._actualizar_panel()
        finally:
            self._actualizando = False
        return True

    def _actualizar_panel(self):
        e = self.mando_actual()
        self.pila_mando.set_visible_child_name("panel")
        nombres = [f"Jugador {m['jugador']}" for m in self.estado["mandos"]]
        if self.sel_jugador.get_model().get_n_items() != len(nombres):
            self.sel_jugador.set_model(Gtk.StringList.new(nombres))
        self.sel_jugador.set_visible(len(nombres) > 1)
        self.sel_jugador.set_selected(self.jugador - 1)
        self.lbl_modelo.set_label(MODELOS.get(e["modelo"], e["modelo"] or "Wiimote"))
        self.lbl_mac.set_label(e["ident"].upper())
        bat = e["bateria"]
        self.nivel_bat.set_value(bat or 0)
        self.lbl_bat.set_label(f"{bat} %" if bat is not None else "?")
        texto = "Extensión: " + EXTENSIONES.get(e["extension"], e["extension"] or "—")
        if e.get("dsu"):
            texto += "  ·  En Dolphin (apuntar con giroscopio" + \
                ("" if e.get("giro_calibrado") else "; déjalo quieto un momento para calibrar") + ")"
        self.lbl_ext.set_label(texto)
        if self.sel_perfil.get_selected() != e["perfil"]:
            self.sel_perfil.set_selected(e["perfil"])
        if self.radios_perfiles and not self.radios_perfiles[e["perfil"]].get_active():
            self.radios_perfiles[e["perfil"]].set_active(True)
        if self.fila_vibracion.get_active() != e["vibracion_on"]:
            self.fila_vibracion.set_active(e["vibracion_on"])
        s = e.get("salida") or {}
        partes = []
        if s.get("teclas"):
            partes.append("Teclas: " + " ".join(s["teclas"]))
        if s.get("raton") or any(s.get("raton_vel", [0, 0])):
            partes.append("Ratón: " + (" ".join(s.get("raton", [])) or "moviéndose"))
        self.lbl_teclas.set_label("  ·  ".join(partes) or "Teclado y ratón virtuales: nada pulsado")
        if self.pila.get_visible_child_name() == "mando":
            for l in self.lienzos:
                l.queue_draw()
        self._comprobacion(e)
        # pulsaciones nuevas (A captura y B salta en la calibración)
        ahora = set(e["botones"])
        nuevas = ahora - self.anterior
        self.anterior = ahora
        if self.cal_i >= 0 and self.pila.get_visible_child_name() == "pruebas":
            if "A" in nuevas:
                self._cal_capturar()
            elif "B" in nuevas:
                self._cal_avanzar(None)

    def _comprobacion(self, e):
        ahora = set(e["botones"])
        self.vistos |= ahora
        for b, chip in self.chips.items():
            for clase in ("visto", "pulsado"):
                chip.remove_css_class(clase)
            if b in ahora:
                chip.add_css_class("pulsado")
            elif b in self.vistos:
                chip.add_css_class("visto")
        for i, v in enumerate(e["acel"]):
            self.acel_min[i] = min(self.acel_min[i], v)
            self.acel_max[i] = max(self.acel_max[i], v)
        if sum(1 for i in range(3) if self.acel_max[i] - self.acel_min[i] > 80) >= 2:
            self.vistos.add("acel")
        if e.get("agitar"):
            self.vistos.add("agitar")
        if e.get("ir"):
            self.vistos.add("ir")
        n = e.get("nunchuk")
        if n and {"C", "Z"} <= self.vistos and max(map(abs, n["stick"])) > 50:
            self.vistos.add("nunchuk")
        for clave, icono in self.filas_sensores.items():
            ok = clave in self.vistos
            icono.set_from_icon_name("object-select-symbolic" if ok else "radio-symbolic")
            if ok:
                icono.add_css_class("success")
            else:
                icono.remove_css_class("success")


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        css = Gtk.CssProvider()
        css.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        ventana = self.get_active_window() or Ventana(self)
        ventana.present()


def main():
    return App().run([])
