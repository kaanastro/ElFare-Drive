#!/usr/bin/env python3
"""ElFare — a local, single-hand mouse for GNOME/X11, with a two-hand game mode.

In the game mode the pedals can come from the feet (pedals.py), seen by a
phone on the floor (phone.py and the ElFare Kamera app in android/).
"""
import argparse
import json
from pathlib import Path
import signal
import time
import traceback

import cv2
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk, GLib

from game import CORNERS, Drive, LOCKS, Wheel, load_settings, save_settings
import pedals
from pedals import PedalModel, Pedals, Teaching
import phone
from phone import PhoneLink
from gamepad import Gamepad, GamepadError
from gestures import Handedness, classify
from guard import Range
from media import VideoPlayer
from pointer import Controller, XPointer
from vision import Stream
from visuals import PedalView, Preview, icon

ROOT = Path(__file__).resolve().parent
GAME_MOVES = (
    ("steer", "Direksiyon", "İki elinle hayali bir direksiyonu\nkavra, çevirerek dön."),
    ("gas", "Gaz", "İki elin de yumruk:\ndireksiyonu sıkıca tut."),
    ("brake", "Fren / geri vites", "İki avucunu kameraya aç (dur\nişareti). Araç durunca geri gider."),
    ("coast", "Gazı bırak", "Bir elini aç, diğeri yumruk kalsın.\nEllerini indirince her şey bırakılır."))
FEET_MOVES = (
    ("steer", "Direksiyon", "Yastık gibi bir cismi iki elinle\ntut, çevirerek dön."),
    ("gas", "Gaz pedalı", "Gaz için öğrettiğin gibi bas.\nNe kadar basarsan o kadar gaz."),
    ("brake", "Fren / geri vites", "Fren için öğrettiğin gibi bas. Araç\ndurunca basılı tut: geri gider."),
    ("coast", "Gazı bırak", "Ayağını pedaldan çek. Ellerin\nkaybolsa da pedallar çalışır."))


def styled(widget, name):
    widget.get_style_context().add_class(name)
    return widget


def label(s, style):
    return styled(Gtk.Label(label=s, xalign=0), style)


def box(vertical=False, gap=0):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                   spacing=gap)


def add(parent, item, grow=False):
    parent.pack_start(item, grow, grow, 0)
    return item


def set_class(widget, name, enabled):
    style = widget.get_style_context()
    if enabled:
        style.add_class(name)
    else:
        style.remove_class(name)


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, index, record=False, promo=False):
        super().__init__(application=app, title="ElFare")
        self.index = index
        self.record = None
        if record:
            # Landmarks only, never camera images. Used to tune gestures.
            folder = ROOT / "kayitlar"
            folder.mkdir(exist_ok=True)
            path = folder / time.strftime("kayit-%Y%m%d-%H%M%S.jsonl")
            self.record = path.open("w", buffering=1)
            print(f"Hareket kaydı: {path}", flush=True)
        self.stream = None
        self.ready = False
        self.closing = False
        self.last_toggle = -10.
        self.activated_at = 0.
        self.pointer_error = ""
        try:
            ptr = XPointer()
        except (OSError, RuntimeError) as e:
            ptr = None
            self.pointer_error = str(e)
        self.ctrl = Controller(ptr)
        self.player = VideoPlayer()
        self.range = Range(index)
        self.handed = Handedness()
        self.calibrate_at = 0.
        self.saved_timer = 0
        self.manual_until = 0.
        # Game mode: two hands steer a virtual Xbox controller (Forza Horizon).
        self.game = False
        self.wheel = Wheel(*load_settings())
        self.pad = None
        self.pad_error = ""
        self.steer_timer = 0
        self.f9_down = False
        self.last_game_toggle = self.game_frame_at = -10.
        # Foot pedals, taught by showing them, and the phone as a second camera.
        self.link = None
        saved = phone.load_settings()
        self.phone_role = saved.get("role") if saved.get("role") in ("pedal", "main") else "pedal"
        self.phone_checked = 0.
        self.phone_asked = None
        self.pedal_model = PedalModel.load()
        self.pedal_reader = Pedals(self.pedal_model) if self.pedal_model else None
        self.feet_on = self.pedal_reader is not None and pedals.load_enabled()
        self.teaching = None
        self.pedal_seq = 0
        self.pedal_view_at = 0.
        self.set_default_size(1080, 738)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_from_file(str(ROOT / "elfare.svg"))
        self.connect("destroy", self.shutdown)
        self.connect("key-press-event", self.keyboard)
        self.build()
        if saved.get("use"):
            self.phone_switch.set_active(True)
        if promo:
            from tanitim import Recorder
            self.preview.recorder = Recorder(ROOT)
        self.start()
        self.timer = GLib.timeout_add(8, self.tick)

    def build(self):
        styled(self, "elfare")
        layout = box(True, 20)
        layout.set_margin_start(26)
        layout.set_margin_end(26)
        layout.set_margin_top(21)
        layout.set_margin_bottom(24)
        self.add(layout)
        top = add(layout, box(gap=12))
        add(top, icon("brand", 39))
        add(top, label("ElFare", "brand"))
        add(top, label("Yerel el takibi", "sub"), True)
        self.settings = add(top, Gtk.MenuButton(label="Mesafe ayarları"))
        pop = styled(Gtk.Popover.new(self.settings), "distance")
        panel = box(True, 10)
        panel.set_border_width(16)
        panel.set_size_request(345, -1)
        pop.add(panel)
        self.limit = self.slider(panel, "En uzak el mesafesi", 40, 200, self.range.limit, 5,
                                 lambda n: f"{round(n)} cm")
        self.limit.connect("value-changed", self.change_limit)
        self.measure = add(panel, label("Elini kameraya göster", "hot"))
        add(panel, label("Ölçüm yaklaşıktır. Ayarlamak için avucunu\nkameradan 70 cm uzakta sabit tut.", "tip"))
        self.calibrate = add(panel, Gtk.Button(label="Bu uzaklığı 70 cm olarak ayarla"))
        self.calibrate.connect("clicked", self.calibrate_range)
        self.calibrate.set_sensitive(False)
        self.confirm = add(panel, label("Varsayılan sınır 85 cm", "sub"))
        panel.show_all()
        self.settings.set_popover(pop)
        self.phone_button = add(top, Gtk.MenuButton(label="Telefon"))
        self.phone_pop = styled(Gtk.Popover.new(self.phone_button), "distance")
        panel = box(True, 10)
        panel.set_border_width(16)
        panel.set_size_request(370, -1)
        self.phone_pop.add(panel)
        line = add(panel, box(gap=10))
        add(line, label("Telefon kamerasını kullan", "title"), True)
        self.phone_switch = add(line, Gtk.Switch())
        self.phone_switch.set_valign(Gtk.Align.CENTER)
        self.phone_switch.connect("notify::active", self.toggle_phone)
        self.phone_status = add(panel, label("Kapalı", "hot"))
        self.phone_status.set_line_wrap(True)
        self.phone_status.set_max_width_chars(40)
        self.phone_asks = add(panel, box(gap=8))
        allow = add(self.phone_asks, styled(Gtk.Button(label="İzin ver"), "primary"), True)
        allow.connect("clicked", lambda *_: self.link and self.link.allow())
        deny = add(self.phone_asks, Gtk.Button(label="Reddet"), True)
        deny.connect("clicked", lambda *_: self.link and self.link.deny())
        add(panel, label("Telefonun görevi", "title"))
        self.role_pedal = add(panel, Gtk.RadioButton.new_with_label(None, "Pedal kamerası (yerde, ayaklara bakar)"))
        role_main = add(panel, Gtk.RadioButton.new_with_label_from_widget(
            self.role_pedal, "Ana kamera (laptop kamerası yerine)"))
        (role_main if self.phone_role == "main" else self.role_pedal).set_active(True)
        self.role_pedal.connect("toggled", self.change_role)
        self.phone_tip = add(panel, label("", "tip"))
        self.phone_tip.set_line_wrap(True)
        self.phone_tip.set_max_width_chars(40)
        panel.show_all()
        self.phone_asks.set_no_show_all(True)
        self.phone_asks.hide()
        self.phone_button.set_popover(self.phone_pop)
        self.game_button = add(top, Gtk.Button(label="Oyun modu"))
        self.game_button.set_tooltip_text("Forza Horizon için iki elle direksiyon. F9 her yerden açar ve kapatır.")
        self.game_button.connect("clicked", self.toggle_game)
        self.fixed = add(top, Gtk.CheckButton(label="Sabit kare hızı"))
        self.fixed.set_active(True)
        self.fixed.set_tooltip_text("Kamera destekliyorsa 60 FPS hedefler. Görüntü karanlıksa kapatıp daha fazla ışık almayı dene.")
        self.fixed.connect("toggled", self.update_fps)
        self.power = add(top, Gtk.Button(label="Kamerayı kapat"))
        self.power.connect("clicked", self.power_clicked)
        body = add(layout, box(gap=25), True)
        left = add(body, box(True, 12), True)
        ratio = add(left, Gtk.AspectFrame(xalign=.5, yalign=.5, ratio=4/3, obey_child=False), True)
        ratio.set_shadow_type(Gtk.ShadowType.NONE)
        self.preview = Preview(self.ctrl)
        ratio.add(self.preview)
        self.tuning = add(left, Gtk.Stack())
        self.tuning.set_vhomogeneous(False)
        tuning = box(gap=26)
        self.tuning.add_named(tuning, "mouse")
        self.speed = self.slider(add(tuning, box(True, 4), True), "İmleç hızı", 0.4, 2., 1., .1,
                                 lambda n: f"{n:.1f}×".replace(".", ","))
        self.delay = self.slider(add(tuning, box(True, 4), True), "Tık bekleme süresi", .12, .42, .22, .02,
                                 lambda n: f"{round(n*1000)} ms")
        tuning.set_homogeneous(True)
        self.delay.set_tooltip_text("Daha hızlı tıklamak için azalt. Yanlışlıkla tıklıyorsan artır.")
        game_page = box(True, 10)
        self.tuning.add_named(game_page, "game")
        steering = add(game_page, box(gap=26))
        steering.set_homogeneous(True)
        self.lock = self.slider(add(steering, box(True, 4), True), "Tam dönüş açısı", *LOCKS,
                                self.wheel.lock, 5, lambda n: f"{round(n)}°")
        self.lock.set_tooltip_text("Direksiyonu bu kadar çevirince tekerlekler sonuna kadar döner. "
                                   "Küçük açı daha çevik, büyük açı daha sakin sürer. Küçük dönüşler "
                                   "her zaman yumuşak, sert dönüş son kısımda gelir.")
        self.corner = self.slider(add(steering, box(True, 4), True), "Virajda gaz",
                                  *(c*100 for c in CORNERS), self.wheel.corner*100, 5,
                                  lambda n: f"%{round(n)}")
        self.corner.set_tooltip_text("Direksiyon sonuna kadar dönükken verilen gaz. Düşük değer virajda "
                                     "kaymayı ve aracın kendi etrafında dönmesini önler; %100 kapalı demek.")
        for slider in (self.lock, self.corner):
            slider.connect("value-changed", self.change_steering)
        feet = add(game_page, box(gap=12))
        self.feet_switch = add(feet, Gtk.Switch())
        self.feet_switch.set_valign(Gtk.Align.CENTER)
        self.feet_switch.set_active(self.feet_on)
        self.feet_switch.set_sensitive(self.pedal_reader is not None)
        self.feet_switch.set_tooltip_text("Gaz ve fren ayaklardan gelir; eller yalnızca direksiyonu "
                                          "(örneğin bir yastığı) çevirir. Önce pedalları öğret.")
        self.feet_switch.connect("notify::active", self.toggle_feet)
        add(feet, label("Ayak pedalları", "title"))
        self.feet_note = add(feet, label("", "tip"), True)
        self.teach = add(feet, Gtk.Button(label="Pedalları öğret"))
        self.teach.set_tooltip_text("Pedal kamerası ayaklarını görsün. Üç adım: ayaklar serbest, "
                                    "gaza bas, frene bas. Yere konan iki nesne de, sağ ve sol ayak da olur.")
        self.teach.connect("clicked", self.teach_clicked)
        foot = add(left, box(True, 3))
        foot.set_size_request(-1, 50)
        foot.set_valign(Gtk.Align.CENTER)
        self.mode = add(foot, label("", "hot"))
        self.hint = add(foot, label("", "tip"))
        self.hint.set_line_wrap(True)
        self.hint.set_max_width_chars(56)
        right = add(body, box(True, 2))
        right.set_size_request(319, -1)
        self.help = add(right, Gtk.Stack(), True)
        self.rows = {}
        mouse_rows = box(True, 2)
        self.help.add_named(mouse_rows, "mouse")
        add(mouse_rows, label("HAREKETLER", "caption"))
        game_rows = box(True, 2)
        self.help.add_named(game_rows, "game")
        self.game_caption = add(game_rows, label("FORZA HORIZON • İKİ ELLE", "caption"))
        mouse_moves = (
            ("move", "İmleci taşı", "Avucun kameraya bakarken beş\nparmağını açıp elini hareket ettir."),
            ("drag", "Tut ve sürükle", "Başparmak ve işaret parmağının\nuçlarını birleştir. Ayırınca bırakır."),
            ("click", "Sol tık", "Elin açıkken işaret parmağının ucunu\nhafifçe öne indirip kaldır. İki kez: çift tık."),
            ("right", "Sağ tık", "Sadece başparmağını yukarı\nkaldırıp 0,4 saniye sabit tut."),
            ("scroll", "Sayfayı kaydır", "Dört parmak açık, başparmak\niçeride. Elini yukarı veya aşağı taşı."),
            ("sweep", "Videoyu sar", "Eli iki kez çevir: sağ elle dışa ileri,\niçe geri sarar; sol elde tersi. 5 sn."),
            ("skip", "Video değiştir", "Yumruk yap, başparmağı yana uzat (eğik\nolabilir). O yöne iki kez it. Her seferde bir."),
            ("pause", "Duraklat / devam et", "Yumruğunu 1 saniye sabit tut.\nDevam etmek için açıp tekrarla."))
        rows = [(mouse_rows, *move) for move in mouse_moves] + [(game_rows, *move) for move in GAME_MOVES]
        self.row_text = {}
        for parent, key, title, hint in rows:
            row = add(parent, styled(box(gap=12), "row"), True)
            self.rows[key] = row
            add(row, icon(key, 40))
            lines = add(row, box(True, 2), True)
            lines.set_valign(Gtk.Align.CENTER)
            self.row_text[key] = add(lines, label(title, "title")), add(lines, label(hint, "tip"))
        for _ in range(len(mouse_moves)-len(GAME_MOVES)):
            # Same row height on both pages.
            add(game_rows, box(), True)
        self.enable = add(right, styled(Gtk.Button(), "primary"))
        self.enable.set_margin_top(8)
        self.enable.connect("clicked", self.toggle)
        self.selection = None

    def slider(self, parent, title, lo, hi, initial, step, format_value):
        line = add(parent, box(gap=10))
        add(line, label(title, "title"), True)
        val = add(line, label(format_value(initial), "value"))
        slider = add(parent, Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step))
        slider.set_value(initial)
        slider.set_draw_value(False)
        slider.connect("value-changed", lambda x: val.set_text(format_value(x.get_value())))
        return slider

    def change_limit(self, slider):
        self.range.limit = int(round(slider.get_value()))
        if self.saved_timer:
            GLib.source_remove(self.saved_timer)
        self.saved_timer = GLib.timeout_add(300, self.save_limit)

    def save_limit(self):
        self.saved_timer = 0
        try:
            self.range.save()
            self.confirm.set_text("Mesafe ayarları kaydedildi")
        except OSError:
            self.confirm.set_text("Ayar kaydedilemedi")
        return False

    def calibrate_range(self, *_):
        self.calibrate_at = time.monotonic() + 4
        self.calibrate.set_sensitive(False)

    def finish_calibration(self):
        self.calibrate_at = 0.
        try:
            ok = self.range.calibrate()
            self.confirm.set_text("Kalibrasyon kaydedildi" if ok else "Önce elini sabit tut")
        except OSError:
            self.confirm.set_text("Kalibrasyon kaydedilemedi")

    def feedback(self, state):
        if self.ctrl.live and not self.ctrl.paused:
            self.ctrl.flash, self.ctrl.flash_at = state, time.monotonic()
            self.preview.queue_draw()

    def update_fps(self, widget):
        if self.stream:
            self.stream.fixed_fps = widget.get_active()

    def start(self):
        if self.stream and self.stream.is_alive():
            return
        self.range.reset()
        self.stream = Stream(self.wanted_source())
        self.stream.fixed_fps = self.fixed.get_active()
        self.stream.check_people = not self.game
        self.stream.need_wrists = self.game and self.feet_on
        self.stream.start()
        self.preview.clear("Kamera başlatılıyor…")
        self.power.set_label("Kamerayı kapat")
        self.power.set_sensitive(True)
        self.fixed.set_sensitive(False)
        self.started = self.last_hand = time.monotonic()
        self.ready = False
        self.refresh()

    def stop(self, message="Kamera kapalı", reason=""):
        if self.game:
            self.leave_game()
        self.player.cancel()
        self.ctrl.switch()
        self.calibrate_at = 0.
        self.measure.set_text("Kamera kapalı")
        self.calibrate.set_sensitive(False)
        self.ready = False
        self.stream.stop.set()
        self.preview.clear(message)
        self.power.set_label("Kamerayı aç")
        self.power.set_sensitive(not self.stream.is_alive())
        self.fixed.set_sensitive(False)
        self.game_button.set_sensitive(False)
        self.highlight(None)
        self.refresh(reason)

    def power_clicked(self, *_):
        if self.stream.stop.is_set():
            self.start()
        else:
            self.stop()

    def refresh(self, note=""):
        self.game_button.set_label("Fare moduna dön" if self.game else "Oyun modu")
        self.game_button.set_sensitive(self.game or self.ready)
        if self.game:
            self.enable.set_label("Oyun modunu kapat     F9")
            self.enable.set_sensitive(True)
            set_class(self.enable, "stop", True)
            self.mode.set_text("Oyun modu: Forza Horizon" + (" · ayak pedalları" if self.feet_on else ""))
            self.hint.set_text(note or (
                "Sanal Xbox kumandası bağlı. GeForce NOW'a geç; oyun görmezse oyunu yeniden başlat."
                if self.pad else self.pad_error))
            return
        active = self.ctrl.live
        self.enable.set_label("Durdur     Esc" if active else "Fareyi etkinleştir     F8")
        self.enable.set_sensitive(bool(self.ctrl.pointer and self.ready))
        set_class(self.enable, "stop", active)
        if self.stream.stop.is_set():
            self.mode.set_text("Fare kontrolü kapalı")
            default = "Yeniden denemek için kamerayı aç."
        elif self.ctrl.paused:
            self.mode.set_text("Kontrol duraklatıldı" if active else "Deneme duraklatıldı")
            default = "Elini aç. Devam etmek için yeniden 1 saniye yumruk yap."
        elif active:
            self.mode.set_text("Masaüstü kontrolü açık")
            default = "Başka bir penceredeyken de Esc ile durdurabilirsin."
        else:
            self.mode.set_text("Deneme modu")
            default = "Beyaz imleçle hareketleri dene. Masaüstü faren etkilenmez."
        self.hint.set_text(note or self.pointer_error or default)

    def keyboard(self, _widget, event):
        if event.keyval == Gdk.KEY_F9:
            # With X11 the key is polled in tick() from every window.
            if not self.ctrl.pointer and time.monotonic()-self.last_game_toggle > .45:
                self.toggle_game()
            return True
        if self.game and event.keyval in (Gdk.KEY_F8, Gdk.KEY_Escape):
            return True
        if event.keyval == Gdk.KEY_F8:
            if time.monotonic()-self.last_toggle > .45:
                self.toggle()
            return True
        if event.keyval == Gdk.KEY_Escape and self.ctrl.live:
            self.toggle()
            return True
        return False

    def toggle(self, *_):
        if self.game:
            self.leave_game()
            return
        if not self.ready or not self.ctrl.pointer:
            return
        self.activated_at = self.last_toggle = time.monotonic()
        self.player.cancel()
        self.ctrl.switch(not self.ctrl.live)
        self.refresh()
        self.highlight(None)
        self.preview.queue_draw()

    def toggle_game(self, *_):
        self.last_game_toggle = time.monotonic()
        if self.game:
            self.leave_game()
        elif self.ready:
            self.enter_game()

    def enter_game(self):
        self.player.cancel()
        self.ctrl.switch()
        self.calibrate_at = 0.
        self.calibrate.set_sensitive(False)
        self.measure.set_text("Oyun modunda ölçülmez")
        if self.pad is None:
            # Created once and kept until ElFare closes, so the game and
            # GeForce NOW keep seeing the same controller between rounds.
            try:
                self.pad = Gamepad()
                self.pad_error = ""
            except GamepadError as e:
                self.pad_error = str(e)
        self.wheel.reset()
        self.stream.check_people = False
        self.stream.need_wrists = self.feet_on
        self.game = True
        self.set_game_texts()
        self.activated_at = self.game_frame_at = time.monotonic()
        self.preview.game, self.preview.pad = Drive(), bool(self.pad)
        self.tuning.set_visible_child_name("game")
        self.help.set_visible_child_name("game")
        self.highlight(None)
        self.refresh()
        self.preview.queue_draw()

    def leave_game(self):
        self.game = False
        self.stream.check_people = True
        self.stream.need_wrists = False
        if self.teaching:
            self.cancel_teaching()
        self.output(Drive())
        self.wheel.reset()
        self.preview.game = None
        self.preview.pedal, self.preview.pedal_note = None, ""
        self.tuning.set_visible_child_name("mouse")
        self.help.set_visible_child_name("mouse")
        self.activated_at = time.monotonic()
        self.highlight(None)
        self.refresh()
        self.preview.queue_draw()

    def output(self, drive):
        if not self.pad:
            return
        try:
            self.pad.send(drive.steer, drive.gas, drive.brake)
        except OSError:
            traceback.print_exc()
            self.close_pad()
            self.pad_error = "Sanal kumandaya yazılamadı. Oyun modunu kapatıp yeniden aç."
            self.preview.pad = False
            self.refresh()

    def close_pad(self):
        pad, self.pad = self.pad, None
        if pad:
            try:
                pad.close()
            except OSError:
                traceback.print_exc()

    def change_steering(self, *_):
        self.wheel.lock = self.lock.get_value()
        self.wheel.corner = self.corner.get_value()/100
        if self.steer_timer:
            GLib.source_remove(self.steer_timer)
        self.steer_timer = GLib.timeout_add(500, self.store_steering)

    def store_steering(self):
        self.steer_timer = 0
        try:
            save_settings(self.wheel.lock, self.wheel.corner)
        except OSError:
            traceback.print_exc()
        return False

    def drive_frame(self, frame, now):
        h, w = frame.rgb.shape[:2]
        hands = (frame.points, *frame.others) if frame.points else ()
        if self.pedal_source() == "kamera" and (self.teaching or self.feet_on):
            # No phone on the floor: this camera sees the feet as well.
            self.feed_pedals(pedals.prepare(frame.rgb, rgb=True), frame.at)
        feet = None
        if self.teaching:
            # Pressing pedals to teach them must not drive the car.
            self.wheel.reset()
            drive = Drive(feet=True)
        else:
            feet = self.foot_pedals(now)
            drive = self.wheel.update(hands, w/h, frame.at, feet, frame.wrists if feet is not None else ())
        self.game_frame_at = now
        if hands or self.teaching or (feet is not None and (frame.wrists or max(feet) > 0)):
            # With the foot pedals the hands may hide behind the object held as the wheel.
            self.last_hand = now
        self.output(drive)
        if self.record:
            self.record.write(json.dumps(dict(
                t=round(frame.at, 4), w=w, h=h, fps=round(frame.fps, 1),
                hands=[[[round(c, 4) for c in lm] for lm in hand] for hand in hands],
                labels=frame.labels, game=[round(drive.steer, 3), round(drive.gas, 2),
                                           round(drive.brake, 2)], state=drive.state,
                feet=[round(v, 2) for v in feet] if feet else None)) + "\n")
        keys = {drive.state} if drive.state in ("gas", "brake", "coast") else set()
        if drive.hands and abs(drive.steer) > .05:
            keys.add("steer")
        self.highlight(keys)
        self.preview.game = drive
        self.preview.update(frame, ())

    def highlight(self, keys):
        keys = frozenset(keys if isinstance(keys, (set, frozenset)) else (keys,) if keys else ())
        if self.selection == keys:
            return
        self.selection = keys
        for row_key, row in self.rows.items():
            set_class(row, "selected", row_key in keys)
            row.queue_draw()

    def tick(self):
        if self.closing:
            return False
        try:
            self._tick()
        except Exception as exc:
            traceback.print_exc()
            self.stop("Kontrol durdu", str(exc) if isinstance(exc, RuntimeError)
                      else "Beklenmeyen bir hata oluştu. Kamerayı yeniden aç.")
        return True

    # ---- Phone camera ----

    def toggle_phone(self, switch, _param):
        on = switch.get_active()
        if on and not self.link:
            self.link = PhoneLink(pedal=self.phone_role == "pedal")
            self.pedal_seq = 0
            self.link.start()
            self.link.ready.wait(1.)
            address = self.link.address()
            self.phone_tip.set_text(
                "Telefona ElFare Kamera uygulamasını kur ve aç; bu bilgisayarı aynı Wi-Fi'de kendisi bulur."
                + (f" Bulamazsa uygulamadaki Adres'e {address} yaz." if address else ""))
        elif not on and self.link:
            self.link.stop()
            self.link = None
            self.phone_tip.set_text("")
        try:
            phone.save_settings({"use": on})
        except OSError:
            traceback.print_exc()
        self.update_phone()
        self.follow_source()
        self.set_game_texts()

    def change_role(self, *_):
        self.phone_role = "pedal" if self.role_pedal.get_active() else "main"
        if self.link:
            self.link.set_pedal(self.phone_role == "pedal")
        try:
            phone.save_settings({"role": self.phone_role})
        except OSError:
            traceback.print_exc()
        self.update_phone()
        self.follow_source()
        self.set_game_texts()

    def update_phone(self):
        link = self.link
        pending = link.pending if link else None
        if link is None:
            status, button = "Kapalı", "Telefon"
        elif link.error:
            status, button = link.error, "Telefon"
        elif pending is not None:
            status, button = f"{pending.model} bağlanmak istiyor.", "Telefon: izin ver?"
        elif link.state == "connected":
            role = "pedal kamerası" if self.phone_role == "pedal" else "ana kamera"
            status, button = f"Bağlı · {link.model} · {round(link.fps)} FPS · {role}", "Telefon · bağlı"
        else:
            status, button = "Telefonda ElFare Kamera açılınca bağlanır.", "Telefon"
        if self.phone_status.get_text() != status:
            self.phone_status.set_text(status)
        if self.phone_button.get_label() != button:
            self.phone_button.set_label(button)
        self.phone_asks.set_visible(pending is not None)
        if pending is None:
            self.phone_asked = None
        elif self.phone_asked != pending.id:
            # A phone nobody allowed yet: ask at once.
            self.phone_asked = pending.id
            self.phone_pop.popup()

    def wanted_source(self):
        link = self.link
        if link and self.phone_role == "main" and link.state == "connected":
            return link
        return self.index

    def follow_source(self):
        """Use the phone as the main camera while it is connected in that role."""
        s = self.stream
        if not s or s.stop.is_set():
            return
        want = self.wanted_source()
        if want is not s.source and not (isinstance(want, int) and want == s.source):
            s.stop.set()
            self.stream = None
            self.start()

    # ---- Foot pedals ----

    def pedal_source(self):
        """"telefon" when a phone is the pedal camera, else "kamera" (the main camera)."""
        return "telefon" if self.link and self.phone_role == "pedal" else "kamera"

    def toggle_feet(self, switch, _param):
        on = switch.get_active() and self.pedal_reader is not None
        if on == self.feet_on:
            return
        self.feet_on = on
        try:
            pedals.save_enabled(on)
        except OSError:
            traceback.print_exc()
        self.wheel.reset()
        self.output(Drive())
        if self.stream:
            self.stream.need_wrists = self.game and on
        self.preview.pedal_note = ""
        self.set_game_texts()
        self.refresh()

    def set_game_texts(self):
        self.game_caption.set_text("FORZA HORIZON • CİSİM VE AYAKLAR" if self.feet_on else
                                   "FORZA HORIZON • İKİ ELLE")
        for key, title, hint in (FEET_MOVES if self.feet_on else GAME_MOVES):
            title_label, hint_label = self.row_text[key]
            title_label.set_text(title)
            hint_label.set_text(hint)
        self.feet_note.set_text("Önce pedalları öğret" if self.pedal_reader is None else
                                "Pedal kamerası: telefon" if self.pedal_source() == "telefon" else
                                "Pedal kamerası: bu kamera")

    def teach_clicked(self, *_):
        if self.teaching:
            self.cancel_teaching()
            self.refresh("Pedal öğretme yarıda kaldı.")
            return
        if not self.game:
            return
        source = self.pedal_source()
        if source == "telefon" and self.link.state != "connected":
            self.refresh("Önce telefonu bağla: telefonda ElFare Kamera'yı aç.")
            return
        self.teaching = Teaching(time.monotonic(), source)
        self.teach.set_label("Vazgeç")
        self.wheel.reset()
        self.output(Drive())
        self.preview.lesson = (self.teaching.prompt, self.teaching.countdown, False)
        self.refresh("Pedal kamerası ayaklarını ve pedalları görsün. Yönergeyi izle.")

    def cancel_teaching(self):
        self.teaching = None
        self.preview.lesson = None
        self.teach.set_label("Pedalları öğret")

    def finish_teaching(self):
        lesson = self.teaching
        self.cancel_teaching()
        if lesson.model is None:
            self.refresh(lesson.message)
            return
        note = "Pedallar öğrenildi ve açıldı."
        try:
            lesson.model.save()
        except OSError:
            traceback.print_exc()
            note = "Pedallar öğrenildi ama kaydedilemedi; ElFare kapanınca unutulur."
        self.pedal_model, self.pedal_reader = lesson.model, Pedals(lesson.model)
        self.feet_switch.set_sensitive(True)
        self.wheel.reset()
        self.feet_switch.set_active(True)
        self.set_game_texts()
        self.refresh(note)

    def feed_pedals(self, small, at, image=None):
        """One frame of the pedal camera. image: its BGR picture for the preview."""
        if self.teaching:
            lesson = self.teaching
            lesson.feed(small, at)
            self.preview.lesson = (lesson.prompt, lesson.countdown, lesson.capturing)
            if lesson.phase in ("done", "failed"):
                self.finish_teaching()
        elif self.feet_on and self.pedal_model.source == self.pedal_source():
            self.pedal_reader.feed(small, at)
        now = time.monotonic()
        if image is None or now < self.pedal_view_at:
            return
        # Keep a 30 Hz schedule. Measuring from the last draw would drop
        # every other frame when the 8 ms GTK tick sees a frame after 32 ms.
        self.pedal_view_at = max(now, self.pedal_view_at + 1/30)
        h, w = image.shape[:2]
        thumb = cv2.cvtColor(cv2.resize(image, (160, max(1, round(160*h/w))), interpolation=cv2.INTER_AREA),
                             cv2.COLOR_BGR2RGB)
        model = self.pedal_model
        # The taught areas only mean something on the camera they were taught with.
        reading = (self.pedal_reader.reading if self.feet_on and not self.teaching
                   and model.source == self.pedal_source() else None)
        self.preview.pedal = PedalView(thumb, (model.mask_gas, model.mask_brake) if reading else None,
                                       reading.gas if reading else 0., reading.brake if reading else 0.)
        self.preview.queue_draw()

    def phone_pedals(self):
        """The newest frame of a phone on the floor, while the game mode runs."""
        link = self.link
        if not self.game:
            return
        latest = link.latest() if link and self.phone_role == "pedal" and link.state == "connected" else None
        if latest is None or time.monotonic() - latest[1] > pedals.STALL:
            if self.preview.pedal is not None:
                self.preview.pedal = None
                self.preview.queue_draw()
            return
        if latest[2] == self.pedal_seq:
            return
        image, at, self.pedal_seq = latest
        self.feed_pedals(pedals.prepare(image), at, image)

    def foot_pedals(self, now):
        """(gas, brake) for the wheel, or None while the hands work the pedals."""
        if not (self.feet_on and self.pedal_reader):
            return None
        source = self.pedal_source()
        if self.pedal_model.source != source:
            note, feet = ("Pedallar telefonla öğretildi; telefonu pedal kamerası yap ya da yeniden öğret"
                          if self.pedal_model.source == "telefon" else
                          "Pedallar bu kamerayla öğretildi; telefonla yeniden öğret"), (0., 0.)
        elif source == "telefon" and self.link.state != "connected":
            note, feet = "Pedal kamerası (telefon) bağlı değil", (0., 0.)
        else:
            reading = self.pedal_reader.check(now)
            note, feet = reading.message, (reading.gas, reading.brake)
        self.preview.pedal_note = note
        return feet

    def _tick(self):
        now = time.monotonic()
        if now-self.phone_checked > .3:
            self.phone_checked = now
            self.update_phone()
            self.follow_source()
        self.phone_pedals()
        s = self.stream
        if s.stop.is_set():
            if not s.is_alive() and not self.power.get_sensitive():
                self.power.set_sensitive(True)
            return
        if s.error and not isinstance(s.source, int) and not s.is_alive():
            # The phone went quiet for a moment (it restarts its camera): start again;
            # wanted_source() falls back to this computer's camera if the phone left.
            self.stream = None
            self.start()
            return
        if s.error:
            self.stop("Kamera kullanılamıyor", s.error)
            return
        now = time.monotonic()
        if self.ctrl.pointer and self.ready:
            down = self.ctrl.pointer.pressed(self.ctrl.pointer.f9)
            if down and not self.f9_down and now-self.last_game_toggle > .45:
                self.toggle_game()
            self.f9_down = down
        reason = self.ctrl.check(now)
        if reason:
            self.player.cancel()
            self.refresh("Kamera gecikti. Fare kontrolü durdu." if reason == "timeout" else "")
            self.highlight(None)
            self.preview.queue_draw()
        if self.ctrl.pointer and self.ctrl.pointer.mouse.active(now) and not self.game:
            self.manual_until = s.ignore_until = now + .04
            if self.ctrl.action.name != "manual":
                self.player.cancel()
                self.ctrl.inhibit("manual")
                self.range.reset()
                self.highlight(None)
                self.preview.queue_draw()
        if now-self.last_hand > 180:
            self.stop("Kamera uykuya alındı", "Üç dakika el algılanmadığı için kamera kapandı.")
            return
        frame = s.read()
        if self.game and now-self.game_frame_at > .25:
            # The camera stalled: never leave the car steering or accelerating.
            self.wheel.reset()
            self.output(Drive())
            self.game_frame_at = now
        if frame is None and self.ctrl.pending and now >= self.motion_due:
            if self.ctrl.finish_motion() and not self.ctrl.live:
                self.preview.queue_draw()
        if frame is None or now-frame.at > .23 or frame.at < self.activated_at:
            if now-self.started > 8:
                self.stop("Görüntü alınamıyor", "Kamerayı kontrol edip yeniden aç.")
            return
        self.started = now
        if not self.ready:
            self.ready = True
            self.fixed.set_sensitive(s.can_adjust)
            self.refresh()
        if self.game:
            self.drive_frame(frame, now)
            return
        self.ctrl.speed = self.speed.get_value()
        h, w = frame.rgb.shape[:2]
        self.ctrl.click_delay = self.delay.get_value()
        points, blocked, side = (), "manual", None
        if frame.at >= self.manual_until:
            hands = (frame.points, *frame.others) if frame.points else ()
            points, blocked = self.range.choose(hands, frame.together, w/h, frame.at)
            for candidate, (name, score) in zip(hands, frame.labels):
                if points and candidate is points:
                    side = self.handed.update(name, score, frame.at)
        estimate = self.range.distance
        self.measure.set_text(f"Tahmini uzaklık   {round(estimate)} cm" if estimate else
                              "Fare kullanımda" if blocked == "manual" else "Elini kameraya göster")
        if self.calibrate_at:
            if now >= self.calibrate_at:
                self.finish_calibration()
            else:
                self.confirm.set_text(f"Avucunu sabit tut   {int(self.calibrate_at-now)+1} sn")
            blocked = "calibrating"
        self.calibrate.set_sensitive(not self.calibrate_at)
        pose = classify(points, w/h, side) if not blocked else None
        if pose:
            self.last_hand = now
        if blocked:
            self.player.cancel()
            self.ctrl.inhibit(blocked)
        else:
            action = self.ctrl.feed(pose, frame.at, smooth=23 <= frame.fps <= 35)
            self.motion_due = now + .016
            if action.pause:
                self.player.cancel()
                self.refresh()
            if action.media and self.ctrl.live and not self.ctrl.paused:
                self.player.send(action.media, self.feedback)
        state = self.ctrl.status(now)
        if self.record:
            self.record.write(json.dumps(dict(
                t=round(frame.at, 4), w=w, h=h, fps=round(frame.fps, 1),
                hands=[[[round(c, 4) for c in lm] for lm in hand]
                       for hand in ((frame.points, *frame.others) if frame.points else ())],
                labels=frame.labels, chosen=bool(points), blocked=blocked,
                live=self.ctrl.live, state=state)) + "\n")
        key = {"release": "drag", "forward": "sweep", "backward": "sweep", "ready_tap": "click",
               "flick": "sweep",
               "next": "skip", "previous": "skip", "thumb_left": "skip", "thumb_right": "skip",
               "up": "scroll", "down": "scroll", "resumed": "pause",
               "paused": "pause"}.get(state, state.removeprefix("ready_").removesuffix("_done"))
        self.highlight(key if key in self.rows else None)
        self.preview.update(frame, points if pose else ())

    def shutdown(self, *_):
        if self.closing:
            return
        self.closing = True
        if self.record:
            self.record.close()
            self.record = None
        if self.preview.recorder:
            self.preview.recorder.close()
            self.preview.recorder = None
        self.player.cancel()
        if self.saved_timer:
            GLib.source_remove(self.saved_timer)
            self.save_limit()
        if self.steer_timer:
            GLib.source_remove(self.steer_timer)
            self.store_steering()
        self.game = False
        self.close_pad()
        if self.link:
            self.link.stop()
        GLib.source_remove(self.timer)
        self.stream.stop.set()
        try:
            if self.ctrl.pointer:
                self.ctrl.pointer.close()
        finally:
            self.stream.join(timeout=2.)


class ElFare(Gtk.Application):
    def __init__(self, index, login=False, record=False, promo=False):
        super().__init__(application_id='local.elfare.GestureMouse')
        self.index = index
        self.window = None
        self.login = login
        self.record = record
        self.promo = promo
        self.waiting = False

    def do_activate(self):
        if self.login:
            # No camera, window or tracking loop until the user opens ElFare.
            self.login = False
            self.hold()
            self.waiting = True
            return
        if not self.window:
            Gtk.Settings.get_default().set_property('gtk-application-prefer-dark-theme', True)
            css = Gtk.CssProvider()
            css.load_from_path(str(ROOT / "style.css"))
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                     Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.window = Window(self, self.index, self.record, self.promo)
            self.window.show_all()
            if self.waiting:
                self.waiting = False
                self.release()
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, self.window.destroy)
        self.window.deiconify()
        self.window.present()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ElFare • Yerel el takibi")
    parser.add_argument("--kamera", type=int, default=0, help="Kamera numarası (varsayılan 0)")
    parser.add_argument("--login", action="store_true", help="Oturum açılışında arka planda hazır bekle")
    parser.add_argument("--kayit", action="store_true",
                        help="El eklem noktalarını kayitlar/ klasörüne yaz (görüntü kaydedilmez)")
    parser.add_argument("--tanitim", action="store_true",
                        help="Tanıtım videosu için ekranı, sesi ve kamera önizlemesini tanitim/ klasörüne kaydet")
    args = parser.parse_args()
    elfare = ElFare(args.kamera, args.login, args.kayit, args.tanitim)
    if args.kayit or args.tanitim:
        # Another ElFare would get the request and ignore the option.
        elfare.register(None)
        if elfare.get_is_remote():
            raise SystemExit("ElFare zaten açık. Önce pencereyi kapat, sonra yeniden başlat.")
    raise SystemExit(elfare.run([]))
