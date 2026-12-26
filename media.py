"""Route deliberate commands only to a single playing video on the session bus."""
import re
import subprocess
from threading import Thread
from time import monotonic
from urllib.parse import urlparse

PATH = "/org/mpris/MediaPlayer2"
PLAYER = "org.mpris.MediaPlayer2.Player"
BUS = "org.freedesktop.DBus"
SITES = ("youtube.com", "youtu.be", "vimeo.com", "twitch.tv", "netflix.com",
         "dailymotion.com", "disneyplus.com", "primevideo.com")
BROWSERS = ("chromium", "chrome", "firefox", "brave", "vivaldi", "opera", "edge")


def normalized(s):
    return " ".join(re.findall(r"\w+", s.casefold()))


def video_kind(name, metadata, foreground):
    url = urlparse(metadata.get("xesam:url", ""))
    host = (url.hostname or "").lower()
    path = url.path.lower()
    title = normalized(metadata.get("xesam:title", ""))
    app = name.split(".")[3].lower()
    if host == "music.youtube.com" or path.endswith((".mp3", ".flac", ".wav", ".m4a", ".ogg", ".aac")):
        return ""
    if path.endswith((".mp4", ".webm", ".mkv", ".mov", ".avi", ".m4v", ".mpg", ".mpeg")):
        return "video"
    if app.startswith(BROWSERS):
        # Chromium often provides a title without the current URL. Require
        # a matching active tab before allowing any keyboard fallback.
        active = normalized(foreground)
        if "youtube music" in active:
            return ""
        if (title and title in active and "youtube" in active.split()
                and "youtube music" not in active):
            return "youtube"
        if title and title in active and any(site.split('.')[0] in active.split() for site in SITES):
            return "video"
    if any(host == site or host.endswith("."+site) for site in SITES):
        return "video"
    return ""


def plan(players, command, foreground):
    playing = [(n, p) for n, p in players if p.get("PlaybackStatus") == "Playing"]
    if len(playing) != 1:
        return None
    name, props = playing[0]
    kind = video_kind(name, props.get("Metadata", {}), foreground)
    if not kind or not props.get("CanControl"):
        return None
    if command in ("forward", "backward") and props.get("CanSeek"):
        return name, "Seek", 5000000 if command == "forward" else -5000000
    if command in ("next", "previous") and props.get("CanGo"+command.title()):
        return name, command.title(), None
    if kind == "youtube":
        return name, "shortcut", {"next": "shift+n", "previous": "shift+p",
                                  "forward": "Right", "backward": "Left"}[command]
    return None


def active_browser():
    try:
        wid = subprocess.check_output(["xdotool", "getactivewindow"], timeout=.12).strip().decode()
        if not wid.isdecimal():
            return None, ""
        props = subprocess.check_output(["xprop", "-id", wid, "WM_CLASS", "_NET_WM_NAME"],
                                        timeout=.12).decode(errors="replace").splitlines()
        if len(props) >= 2 and any(b in props[0].lower() for b in BROWSERS):
            return wid, props[1].partition(" = ")[2]
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None, ""


class VideoPlayer:
    def __init__(self):
        self.generation = 0

    def cancel(self):
        self.generation += 1

    def send(self, command, feedback):
        # D-Bus queries must not delay pointer release or Escape handling.
        from gi.repository import Gio, GLib
        self.cancel()
        token, started = self.generation, monotonic()

        def deliver(result):
            if token == self.generation:
                feedback(result)
            return False

        def run():
            try:
                bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
                def call(name, path, iface, method, args=None):
                    return bus.call_sync(name, path, iface, method, args, None,
                                         Gio.DBusCallFlags.NO_AUTO_START, 220, None).unpack()
                names, = call(BUS, "/org/freedesktop/DBus", BUS, "ListNames")
                players = []
                for name in names:
                    if name.startswith("org.mpris.MediaPlayer2."):
                        props, = call(name, PATH, BUS+".Properties", "GetAll",
                                      GLib.Variant("(s)", (PLAYER,)))
                        players.append((name, props))
                wid, title = active_browser()
                target = plan(players, command, title)
                if token != self.generation or monotonic()-started > .55:
                    return
                if not target:
                    GLib.idle_add(deliver, "no_video")
                    return
                name, method, value = target
                if method == "shortcut":
                    if not wid or (wid, title) != active_browser() or token != self.generation:
                        return
                    subprocess.run(["xdotool", "key", "--delay", "8", value],
                                   check=True, timeout=.25)
                else:
                    args = GLib.Variant("(x)", (value,)) if method == "Seek" else None
                    call(name, PATH, PLAYER, method, args)
                GLib.idle_add(deliver, command)
            except (GLib.Error, OSError, subprocess.SubprocessError, ValueError, IndexError):
                GLib.idle_add(deliver, "no_video")
        Thread(target=run, daemon=True).start()
