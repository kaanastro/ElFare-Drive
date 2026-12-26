"""Video and vector overlays. No screenshots or video files are created."""
import math
import time

import cairo
import gi
import numpy as np
gi.require_version('Gtk', '3.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango, PangoCairo

MINT = "64ebbe"
GOLD = "ffcd76"
BLUE = "89caff"
WHITE = "f8fcff"


def color(cr, hex_color, alpha=1.):
    cr.set_source_rgba(*(x/255. for x in bytes.fromhex(hex_color)), alpha)


def round_rect(cr, x, y, w, h, r):
    cr.new_sub_path()
    for i, (cx, cy) in enumerate(((x+w-r, y+r), (x+w-r, y+h-r), (x+r, y+h-r), (x+r, y+r))):
        cr.arc(cx, cy, r, (i-1)*math.pi/2, i*math.pi/2)
    cr.close_path()


def path(cr, *coords):
    cr.move_to(*coords[0])
    for xy in coords[1:]:
        cr.line_to(*xy)


def draw_icon(widget, cr, kind):
    cr.scale(widget.get_allocated_width()/40, widget.get_allocated_height()/40)
    cr.set_line_width(1.8)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    if kind == "brand":
        color(cr, MINT)
        round_rect(cr, 0, 0, 40, 40, 12)
        cr.fill()
        color(cr, "0d2623")
        cr.set_line_width(2.5)
        for x, y, dx, dy in [(9, 9, 5, 5), (31, 9, -5, 5), (9, 31, 5, -5)]:
            path(cr, (x+dx, y), (x, y), (x, y+dy))
            cr.stroke()
        path(cr, (15, 15), (31, 21), (25, 23), (31, 29), (29, 31), (23, 25), (21, 31))
        cr.close_path()
        cr.fill()
        return
    active = widget.get_parent().get_style_context().has_class("selected")
    color(cr, "245045" if active else "252f3c")
    round_rect(cr, 0, 0, 40, 40, 11)
    cr.fill()
    color(cr, MINT if active else "bfcfe1")
    if kind == "move":
        path(cr, (11, 22), (11, 12))
        cr.curve_to(11, 9, 15, 9, 15, 12)
        cr.line_to(15, 18)
        cr.line_to(15, 9)
        cr.curve_to(15, 6, 19, 6, 19, 9)
        cr.line_to(19, 18)
        cr.line_to(19, 7)
        cr.curve_to(19, 4, 23, 4, 23, 7)
        cr.line_to(23, 18)
        cr.line_to(23, 10)
        cr.curve_to(23, 7, 27, 7, 27, 10)
        cr.line_to(27, 23)
        cr.line_to(30, 19)
        cr.curve_to(32, 17, 35, 19, 33, 22)
        cr.line_to(28, 30)
        cr.curve_to(23, 37, 11, 35, 11, 22)
    elif kind == "drag":
        # Thumb and index touch at the right of the palm.
        path(cr, (10, 23), (8, 13))
        cr.curve_to(7, 10, 11, 9, 12, 12)
        path(cr, (12, 12), (14, 18), (12, 8))
        cr.curve_to(12, 5, 16, 5, 16, 8)
        path(cr, (16, 8), (18, 17), (18, 7))
        cr.curve_to(18, 4, 22, 4, 22, 7)
        cr.line_to(22, 16)
        cr.curve_to(25, 10, 32, 11, 33, 17)
        cr.curve_to(33, 19, 30, 20, 29, 18)
        cr.curve_to(26, 14, 22, 21, 25, 23)
        cr.curve_to(29, 26, 28, 18, 32, 19)
        cr.curve_to(36, 20, 31, 34, 21, 34)
        cr.curve_to(13, 34, 11, 28, 10, 23)
    elif kind == "right":
        round_rect(cr, 6, 18, 6, 14, 1.5)
        cr.move_to(12, 19)
        cr.curve_to(19, 15, 19, 11, 20, 7)
        cr.curve_to(26, 5, 25, 13, 24, 16)
        cr.line_to(31, 16)
        cr.curve_to(36, 16, 32, 25, 31, 30)
        cr.curve_to(30, 35, 19, 32, 12, 31)
    elif kind == "scroll":
        path(cr, (14, 13), (20, 7), (26, 13))
        path(cr, (20, 8), (20, 32))
        path(cr, (14, 27), (20, 33), (26, 27))
        path(cr, (9, 17), (9, 23))
        path(cr, (31, 17), (31, 23))
    elif kind == "pause":
        cr.arc(20, 20, 13, 0, math.tau)
        cr.stroke()
        cr.set_line_width(3.5)
        path(cr, (16, 15), (16, 25))
        path(cr, (24, 15), (24, 25))
    elif kind == "sweep":
        path(cr, (8, 20), (32, 20))
        path(cr, (14, 14), (8, 20), (14, 26))
        path(cr, (26, 14), (32, 20), (26, 26))
    elif kind == "skip":
        path(cr, (9, 12), (19, 20), (9, 28), (9, 12))
        path(cr, (21, 12), (31, 20), (21, 28), (21, 12))
    elif kind == "steer":
        cr.arc(20, 20, 13, 0, math.tau)
        cr.new_sub_path()
        cr.arc(20, 20, 3.5, 0, math.tau)
        path(cr, (7, 20), (16.5, 20))
        path(cr, (23.5, 20), (33, 20))
        path(cr, (20, 23.5), (20, 33))
    elif kind == "gas":
        round_rect(cr, 13, 6, 14, 28, 4)
        for y in (13, 20, 27):
            path(cr, (17, y), (23, y))
    elif kind == "brake":
        corners = [(20+13*math.cos(math.pi/8+i*math.pi/4), 20+13*math.sin(math.pi/8+i*math.pi/4))
                   for i in range(8)]
        path(cr, *corners)
        cr.close_path()
        path(cr, (14, 20), (26, 20))
    elif kind == "coast":
        path(cr, (14, 28), (14, 12), (26, 28), (26, 12))
    elif kind == "click":
        path(cr, (18, 25), (18, 14))
        cr.curve_to(18, 11, 22, 11, 22, 14)
        cr.line_to(22, 21)
        cr.curve_to(23, 19, 26, 20, 26, 22)
        cr.curve_to(27, 20, 30, 22, 30, 24)
        path(cr, (30, 24), (30, 29), (27, 34), (17, 34), (10, 25))
        cr.curve_to(9, 22, 12, 21, 14, 23)
        cr.line_to(18, 26)
        cr.new_sub_path()
        cr.arc(20, 14, 7.5, 2.7, 6.65)
    cr.stroke()


def icon(kind, size):
    area = Gtk.DrawingArea()
    area.set_size_request(size, size)
    area.set_valign(Gtk.Align.CENTER)
    area.connect('draw', draw_icon, kind)
    return area


def text(cr, x, y, s, size, tint=WHITE, anchor=0., bold=False):
    layout = PangoCairo.create_layout(cr)
    font = Pango.FontDescription.from_string('Cantarell Bold' if bold else 'Cantarell')
    font.set_absolute_size(size*Pango.SCALE)
    layout.set_font_description(font)
    layout.set_text(s, -1)
    w, h = layout.get_pixel_size()
    cr.move_to(round(x-w*anchor), round(y-h/2))
    color(cr, tint)
    PangoCairo.show_layout(cr, layout)


def skeleton(cr, points, w, h, tint):
    coords = [(x*w, y*h) for x, y, _ in points]
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    for thick, c, a in [(4., "011611", .42), (2., tint, .94)]:
        color(cr, c, a)
        cr.set_line_width(thick)
        for group in ((0, 1, 2, 3, 4), (0, 5, 9, 13, 17, 0), *(range(i, i+4) for i in (5, 9, 13, 17))):
            path(cr, *(coords[i] for i in group))
            cr.stroke()
    for i, (x, y) in enumerate(coords):
        cr.arc(x, y, 4.5 if i%4 == 0 else 3, 0, math.tau)
        color(cr, WHITE)
        cr.fill_preserve()
        color(cr, "0d352c", .9)
        cr.set_line_width(1.25)
        cr.stroke()


def cursor(cr, x, y, held, elapsed, accent):
    cr.save()
    cr.new_path()
    cr.translate(x, y)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    if held or elapsed < .46:
        cr.arc(0, 0, 14 if held else 8 + 62*elapsed, 0, math.tau)
        color(cr, GOLD if held else accent, .96 if held else max(0., 1.-elapsed*2))
        cr.set_line_width(3)
        cr.stroke()
    path(cr, (0, 0), (2, 21), (7, 16), (12, 25), (16, 23), (11, 14), (19, 13))
    cr.close_path()
    color(cr, "09131d")
    cr.set_line_width(3.5)
    cr.stroke_preserve()
    color(cr, GOLD if held else WHITE)
    cr.fill()
    cr.restore()


STATES = {
    "calibrating": "Kalibrasyon için avucunu sabit tut",
    "far": "El mesafe sınırının dışında",
    "manual": "Fiziksel fare kullanımda",
    "changed": "El değişti, izleme yenileniyor",
    "crowd": "Eller ayırt edilemedi, kontrol bekliyor",
    "flick": "Sarmak için eli iki kez çevir: dışa ya da içe",
    "video_wait": "Yeni hareket için bekle",
    "forward": "5 saniye ileri",
    "backward": "5 saniye geri",
    "thumb_right": "Sonraki video: sağa iki kez it",
    "thumb_left": "Önceki video: sola iki kez it",
    "next": "Sonraki video",
    "previous": "Önceki video",
    "no_video": "Oynatılan uygun video bulunamadı",
    "missing": "Elini kameraya göster",
    "rest": "El algılandı",
    "move": "İmleç hareketi",
    "ready_drag": "Parmak uçlarını bir arada tut",
    "ready_right": "Sağ tık için sabit tut",
    "right": "Sağ tık",
    "right_done": "Sağ tık yapıldı",
    "ready_pause": "Yumruğunu sabit tut",
    "pause": "Duraklatıldı",
    "paused": "Duraklatıldı",
    "resumed": "Kontrol devam ediyor",
    "pause_done": "Devam etmek için elini aç",
    "ready_scroll": "Kaydırmaya hazırlan",
    "scroll": "Kaydırmak için elini yukarı veya aşağı taşı",
    "up": "↑  Yukarı kaydır",
    "down": "↓  Aşağı kaydır",
    "drag": "Sol tuş basılı",
    "release": "Bırakıldı",
    "click_done": "Tekrar tıklamak için elini aç",
    "ready_click": "İşaret parmağını sabit tut",
    "ready_tap": "Parmağı kaldırınca tıklar",
    "click": "Sol tık",
}

CORAL = "ff8b7b"
GAME_STATES = {
    "missing": "İki elini direksiyon tutar gibi göster",
    "one_hand": "Diğer elini de göster",
    "gas": "Gaz",
    "brake": "Fren",
    "coast": "Boşta",
}
FEET_STATES = {**GAME_STATES, "missing": "Direksiyon yaptığın cismi iki elinle tut"}


def palm_center(points):
    return tuple(sum(points[i][j] for i in (0, 5, 9, 13, 17))/5 for j in (0, 1))


def wheel_overlay(cr, drive, w, h):
    if not drive.hands:
        return
    for points, grip in zip(drive.hands, drive.grips):
        skeleton(cr, points, w, h, MINT if grip == "fist" else CORAL if grip == "open" else WHITE)
    (x0, y0), (x1, y1) = ((x*w, y*h) for x, y in map(palm_center, drive.hands))
    cx, cy = (x0+x1)/2, (y0+y1)/2
    r = max(1., math.hypot(x1-x0, y1-y0)/2)
    ux, uy = (x1-x0)/(2*r), (y1-y0)/(2*r)
    tint = {"gas": MINT, "brake": CORAL}.get(drive.state, WHITE)
    cr.new_path()
    cr.arc(cx, cy, r, 0, math.tau)
    for thick, c, a in ((9, "08121c", .5), (4, tint, .85)):
        color(cr, c, a)
        cr.set_line_width(thick)
        cr.stroke_preserve()
    cr.new_path()
    path(cr, (x0, y0), (x1, y1))
    cr.move_to(cx, cy)
    cr.line_to(cx-uy*r, cy+ux*r)
    color(cr, tint, .45)
    cr.set_line_width(3)
    cr.stroke()
    # The top of the wheel shows how far it is turned.
    cr.arc(cx+uy*r, cy-ux*r, 8, 0, math.tau)
    color(cr, GOLD)
    cr.fill_preserve()
    color(cr, "08121c", .8)
    cr.set_line_width(2)
    cr.stroke()


def game_hud(cr, drive, w, h):
    text(cr, 22, h-30, (FEET_STATES if drive.feet else GAME_STATES)[drive.state], 20, WHITE, 0., True)
    # Steering, centre out.
    left, width, y = 22, 220, h-62
    round_rect(cr, left, y, width, 6, 3)
    color(cr, WHITE, .25)
    cr.fill()
    mid = left+width/2
    span = drive.steer*width/2
    if abs(span) >= 1:
        round_rect(cr, min(mid, mid+span), y, abs(span), 6, 3)
        color(cr, GOLD)
        cr.fill()
    cr.rectangle(mid-1, y-4, 2, 14)
    color(cr, WHITE, .8)
    cr.fill()
    # Pedals.
    for x, name, value, c in ((w-78, "FREN", drive.brake, CORAL), (w-36, "GAZ", drive.gas, MINT)):
        top, height = h-98, 56
        round_rect(cr, x-7, top, 14, height, 5)
        color(cr, WHITE, .2)
        cr.fill()
        if value > 0:
            round_rect(cr, x-7, top+height*(1-value), 14, height*value, 5)
            color(cr, c)
            cr.fill()
        text(cr, x, h-28, name, 12, c if value > 0 else WHITE, .5, True)


class PedalView:
    """The pedal camera, small, with each taught area painted as far as its pedal is down."""

    def __init__(self, thumb, masks=None, gas=0., brake=0.):
        h, w = thumb.shape[:2]
        self.pix = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(np.ascontiguousarray(thumb).tobytes()), GdkPixbuf.Colorspace.RGB, False, 8, w, h, w*3)
        self.layer = None
        if masks is not None:
            mask_gas, mask_brake = masks
            mh, mw = mask_gas.shape
            # Cairo's ARGB32 is premultiplied, stored B, G, R, A on this little-endian machine.
            self.data = np.zeros((mh, mw, 4), np.uint8)
            for mask, tint, value in ((mask_gas, MINT, gas), (mask_brake, CORAL, brake)):
                a = .3 + .6*value
                r, g, b = bytes.fromhex(tint)
                self.data[mask] = (round(b*a), round(g*a), round(r*a), round(255*a))
            self.layer = cairo.ImageSurface.create_for_data(self.data, cairo.FORMAT_ARGB32, mw, mh, mw*4)


def pedal_pip(cr, view, x, y, width):
    pw, ph = view.pix.get_width(), view.pix.get_height()
    height = width*ph/pw
    cr.save()
    round_rect(cr, x, y, width, height, 10)
    cr.clip()
    cr.save()
    cr.translate(x, y)
    cr.scale(width/pw, height/ph)
    Gdk.cairo_set_source_pixbuf(cr, view.pix, 0, 0)
    cr.paint()
    cr.restore()
    if view.layer:
        cr.translate(x, y)
        cr.scale(width/view.layer.get_width(), height/view.layer.get_height())
        cr.set_source_surface(view.layer, 0, 0)
        cr.paint()
    cr.restore()
    round_rect(cr, x, y, width, height, 10)
    color(cr, WHITE, .55)
    cr.set_line_width(1.5)
    cr.stroke()
    text(cr, x+width, y+height+13, "PEDAL KAMERASI", 11, WHITE, 1., True)
    return height


def lesson_card(cr, lesson, w, h):
    """The instruction while the pedals are taught, with a countdown."""
    prompt, countdown, capturing = lesson
    cw, ch = min(470, w-40), 150
    x, y = (w-cw)/2, h*.56 - ch/2
    round_rect(cr, x, y, cw, ch, 18)
    color(cr, "08121c", .84)
    cr.fill()
    text(cr, w/2, y+40, prompt, 22, WHITE, .5, True)
    if capturing:
        text(cr, w/2, y+100, "Böyle tut…", 30, MINT, .5, True)
    else:
        text(cr, w/2, y+100, str(max(1, math.ceil(countdown))), 52, GOLD, .5, True)


class Preview(Gtk.DrawingArea):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.set_size_request(480, 360)
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.connect("draw", self.draw_frame)
        self.game = None           # the latest Drive while the game mode is on
        self.pad = False           # a virtual controller receives the input
        self.recorder = None       # tanitim.Recorder while recording a promo
        self.pedal = None          # PedalView of the pedal camera in the game mode
        self.lesson = None         # (prompt, countdown, capturing) while pedals are taught
        self.pedal_note = ""       # why the foot pedals read nothing
        self.clear("Kamera başlatılıyor…")

    def clear(self, message):
        self.message = message
        self.pix = None
        self.points = ()
        self.queue_draw()

    def update(self, frame, points):
        self.points = points
        self.fps = int(round(frame.fps))
        h, w, _ = frame.rgb.shape
        self.pix = GdkPixbuf.Pixbuf.new_from_bytes(
            GLib.Bytes.new(frame.rgb.tobytes()), GdkPixbuf.Colorspace.RGB, False, 8, w, h, w*3)
        self.queue_draw()
        if self.recorder:
            self.recorder.frame(self)

    @staticmethod
    def shade(cr, w, h):
        shade = cairo.LinearGradient(0, 0, 0, h)
        for stop, a in ((0, .55), (.21, 0.), (.72, 0.), (1., .79)):
            shade.add_color_stop_rgba(stop, .018, .04, .07, a)
        cr.set_source(shade)
        cr.paint()

    def draw_frame(self, widget, cr):
        self.paint(cr, self.get_allocated_width(), self.get_allocated_height())

    def paint(self, cr, w, h, corners=18, clean=False):
        # clean: no status line on top (promo recording).
        cr.save()
        round_rect(cr, 0, 0, w, h, max(.1, corners))
        cr.clip()
        color(cr, "0a1017")
        cr.paint()
        if not self.pix:
            color(cr, "223a3c")
            cr.set_line_width(2)
            for sign_x in (-1, 1):
                for sign_y in (-1, 1):
                    x, y = w/2+sign_x*38, h/2-24+sign_y*29
                    path(cr, (x-16*sign_x, y), (x, y), (x, y-16*sign_y))
                    cr.stroke()
            cr.arc(w/2, h/2-24, 12, 0, math.tau)
            color(cr, MINT, .8)
            cr.stroke()
            text(cr, w/2, h/2+36, self.message, 17, "c7d4e4", .5, True)
            cr.restore()
            return
        cw, ch = self.pix.get_width(), self.pix.get_height()
        ratio = min(w/cw, h/ch)
        rw, rh = cw*ratio, ch*ratio
        cr.save()
        cr.translate((w-rw)/2, (h-rh)/2)
        cr.save()
        cr.scale(ratio, ratio)
        Gdk.cairo_set_source_pixbuf(cr, self.pix, 0, 0)
        cr.paint()
        cr.restore()
        if self.game is not None:
            wheel_overlay(cr, self.game, rw, rh)
            cr.restore()
            self.shade(cr, w, h)
            if not clean:
                color(cr, MINT if self.pad else GOLD)
                cr.arc(24, 27, 4, 0, math.tau)
                cr.fill()
                text(cr, 36, 27, "OYUN MODU · " + ("KUMANDA BAĞLI" if self.pad else "YALNIZCA ÖNİZLEME"),
                     13, WHITE, 0., True)
            if self.fps and not clean:
                text(cr, w-20, 27, f"{self.fps} FPS", 13, WHITE, 1., True)
            game_hud(cr, self.game, w, h)
            if self.pedal:
                width = min(176., w*.26)
                pedal_pip(cr, self.pedal, w-20-width, 44, width)
            if self.pedal_note:
                text(cr, 22, h-90, self.pedal_note, 15, GOLD, 0., True)
            if self.lesson:
                lesson_card(cr, self.lesson, w, h)
            cr.restore()
            return
        ctrl = self.controller
        act, now = ctrl.action, time.monotonic()
        state = ctrl.status(now)
        tint = GOLD if act.held or ctrl.paused else (
            BLUE if state in ("ready_right", "right", "right_done", "up", "down", "scroll") else MINT)
        if self.points:
            skeleton(cr, self.points, rw, rh, tint)
            if act.name in ("click", "click_done", "ready_click", "ready_tap", "ready_drag", "drag"):
                # Mark the active fingertips so drag and click are easy to tell apart.
                drag = act.name in ("ready_drag", "drag")
                for tip in ((4, 8) if drag else (8,)):
                    x, y, _ = self.points[tip]
                    cr.new_path()
                    cr.arc(x*rw, y*rh, 10, 0, math.tau)
                    color(cr, "08121c", .75)
                    cr.set_line_width(5)
                    cr.stroke_preserve()
                    color(cr, GOLD if drag else MINT)
                    cr.set_line_width(2.5)
                    cr.stroke()
        cr.restore()
        self.shade(cr, w, h)
        mode = "FARE ETKİN" if ctrl.live else "ÖNİZLEME"
        if ctrl.paused:
            mode = "DURAKLATILDI" if ctrl.live else "ÖNİZLEME DURAKLATILDI"
        if not clean:
            color(cr, GOLD if ctrl.paused else MINT if ctrl.live else WHITE)
            cr.arc(24, 27, 4, 0, math.tau)
            cr.fill()
            text(cr, 36, 27, mode, 13, WHITE, 0., True)
        if self.fps and not clean:
            text(cr, w-20, 27, f"{self.fps} FPS", 13, WHITE, 1., True)
        if act.progress:
            cr.new_path()
            for length, alpha in ((1., .25), (act.progress, 1.)):
                round_rect(cr, 22, h-57, max(4., 160*length), 4, 2)
                color(cr, tint, alpha)
                cr.fill()
        text(cr, 22, h-30, STATES[state], 20, WHITE, 0., True)
        if not ctrl.live and not ctrl.paused:
            x, y = ctrl.preview
            age = now-ctrl.flash_at if ctrl.flash in ("click", "right") else 10.
            cursor(cr, 10+x*(w-40), 40+y*(h-110), act.held, age, BLUE if ctrl.flash=="right" else MINT)
        cr.restore()
